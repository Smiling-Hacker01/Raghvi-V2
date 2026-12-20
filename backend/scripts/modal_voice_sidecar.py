"""Modal GPU voice-cloning sidecar for Raghvi V2 (official AI4Bharat IndicF5).

This serves the SAME HTTP contract the backend expects from the IndicF5 sidecar
(`POST /synthesize` -> raw WAV bytes), but hosted on Modal so it has a stable HTTPS
URL, a real GPU, and scale-to-zero (you only pay while it is synthesizing — Modal's
free Starter credits comfortably cover a personal app).

Raghvi's reference voice (the clip to clone) and its transcript are NOT baked into the
image. You upload them once after deploy; they persist in a Modal Volume. This keeps the
clip out of git and lets you swap the voice any time without redeploying.

────────────────────────────────────────────────────────────────────────────
ONE-TIME SETUP
────────────────────────────────────────────────────────────────────────────
1. Install + log in (free):
       pip install modal
       modal token new

2. IndicF5 is a GATED Hugging Face model — create a Modal secret named "huggingface"
   holding your HF token (accept the model terms at https://huggingface.co/ai4bharat/IndicF5):
       modal secret create huggingface HF_TOKEN=hf_xxx

3. Deploy:
       modal deploy backend/scripts/modal_voice_sidecar.py
   Modal prints a base URL like  https://<you>--raghvi-indicf5-web.modal.run

4. Register Raghvi's voice (the "yor" clip) + its exact transcript (Devanagari):
       curl -X POST "<BASE_URL>/upload_sample" \
            -F "audio_file=@yor-audio-raghvi.mpeg" \
            -F "reference_text=<exact Hindi line spoken in that clip>"

5. Point the backend at it — set on Render (or .env):
       INDICF5_ENDPOINT_URL=<BASE_URL>
   The backend already calls `<BASE_URL>/synthesize`; when it is reachable, Raghvi
   speaks in the cloned voice, otherwise it falls back to edge_tts automatically.

Verify endpoints:  GET <BASE_URL>/health   (shows gpu + whether a reference is registered)

NOTE: Modal's Python API evolves; if a decorator name differs, check modal.com/docs.
Tested against the modal 0.6x / 1.x "App + asgi_app" style.
"""

import io
import logging
from typing import Annotated

import modal

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("raghvi_modal_indicf5")

APP_NAME = "raghvi-indicf5"
REF_DIR = "/refs"
REF_AUDIO = f"{REF_DIR}/reference_voice.wav"
REF_TEXT = f"{REF_DIR}/reference_text.txt"
OUTPUT_SAMPLE_RATE = 24000  # IndicF5 synthesises at 24 kHz

# A sensible default transcript used only until you upload your own reference. It must
# match whatever clip is registered, so always pass reference_text on /upload_sample.
FALLBACK_REFERENCE_TEXT = "नमस्ते, मैं राघवी हूँ।"

image = (
    # Python 3.11: Modal >= 1.7 dropped 3.10 image support.
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "ffmpeg")
    .pip_install(
        "torch",
        "transformers==4.50.0",
        "soundfile",
        "librosa",
        "numpy",
        "huggingface_hub",
        "fastapi[standard]",
        "python-multipart",
    )
    # Official IndicF5 package (provides the model's custom code loaded via trust_remote_code)
    .pip_install("git+https://github.com/ai4bharat/IndicF5.git")
)

app = modal.App(APP_NAME)
ref_volume = modal.Volume.from_name("raghvi-voice-ref", create_if_missing=True)

# Loaded once per warm container and reused across requests.
_MODEL = None


def _load_model():
    """Load IndicF5 onto the GPU once per container (cached in a module global)."""
    global _MODEL
    if _MODEL is not None:
        return _MODEL

    import os

    import torch
    from huggingface_hub import login
    from transformers import AutoModel

    token = os.environ.get("HF_TOKEN")
    if token:
        login(token=token)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    logger.info(f"Loading ai4bharat/IndicF5 onto {device} ...")
    model = AutoModel.from_pretrained("ai4bharat/IndicF5", trust_remote_code=True)
    model = model.to(device)
    _MODEL = model
    logger.info("IndicF5 ready.")
    return _MODEL


def _read_reference():
    """Return (ref_audio_path, ref_text) from the Volume, or (None, fallback)."""
    import os

    ref_volume.reload()
    audio = REF_AUDIO if os.path.exists(REF_AUDIO) else None
    text = FALLBACK_REFERENCE_TEXT
    if os.path.exists(REF_TEXT):
        with open(REF_TEXT, encoding="utf-8") as fh:
            saved = fh.read().strip()
            if saved:
                text = saved
    return audio, text


def _save_reference(raw: bytes, reference_text: str) -> str:
    """Decode an uploaded clip to clean 24 kHz mono WAV and persist it + its transcript."""
    import librosa
    import soundfile as sf

    wave, _sr = librosa.load(io.BytesIO(raw), sr=OUTPUT_SAMPLE_RATE, mono=True)
    sf.write(REF_AUDIO, wave, OUTPUT_SAMPLE_RATE, format="WAV")
    text = reference_text.strip()
    with open(REF_TEXT, "w", encoding="utf-8") as fh:
        fh.write(text)
    ref_volume.commit()
    return text


def _synthesize(text: str, ref_audio: str, ref_text: str) -> bytes:
    """Run IndicF5 and return WAV bytes."""
    import numpy as np
    import soundfile as sf

    model = _load_model()
    audio = model(text, ref_audio_path=ref_audio, ref_text=ref_text)

    # IndicF5 returns a float waveform (sometimes int16); normalise to float32 [-1, 1].
    audio = np.asarray(audio)
    if audio.dtype == np.int16:
        audio = audio.astype(np.float32) / 32768.0
    else:
        audio = audio.astype(np.float32)

    buf = io.BytesIO()
    sf.write(buf, audio, OUTPUT_SAMPLE_RATE, format="WAV")
    return buf.getvalue()


@app.function(
    image=image,
    gpu="T4",
    volumes={REF_DIR: ref_volume},
    secrets=[modal.Secret.from_name("huggingface")],
    scaledown_window=120,  # keep warm 2 min after a request, then scale to zero
    timeout=600,
    max_containers=2,
)
@modal.asgi_app()
def web():
    """FastAPI app exposing the contract the Raghvi backend calls."""
    from fastapi import FastAPI, File, Form, HTTPException, UploadFile
    from fastapi.responses import Response
    from pydantic import BaseModel

    api = FastAPI(title="Raghvi IndicF5 (Modal)", version="1.0.0")

    class SynthesisRequest(BaseModel):
        text: str
        language: str | None = "hi"
        speed: float | None = 1.0
        reference_text: str | None = None

    @api.get("/health")
    @api.get("/")
    def health():
        import torch

        audio, _ = _read_reference()
        return {
            "status": "ready",
            "service": "raghvi-indicf5-modal",
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
            "has_reference_audio": audio is not None,
        }

    @api.post("/upload_sample")
    async def upload_sample(
        audio_file: Annotated[UploadFile, File()],
        reference_text: Annotated[str, Form()],
    ):
        """Register Raghvi's reference clip + its transcript (persisted in the Volume)."""
        raw = await audio_file.read()
        saved_text = _save_reference(raw, reference_text)
        return {"status": "success", "reference_text": saved_text}

    @api.post("/synthesize")
    def synthesize(req: SynthesisRequest):
        text = (req.text or "").strip()
        if not text:
            raise HTTPException(status_code=422, detail="text is required")

        ref_audio, ref_text = _read_reference()
        if ref_audio is None:
            raise HTTPException(
                status_code=503,
                detail="No reference voice registered. POST /upload_sample first.",
            )
        ref_text = req.reference_text or ref_text

        try:
            wav_bytes = _synthesize(text, ref_audio, ref_text)
        except Exception as exc:  # noqa: BLE001 - surface synthesis errors to the caller
            logger.exception("Synthesis failed")
            raise HTTPException(status_code=500, detail=f"synthesis failed: {exc}") from exc

        return Response(content=wav_bytes, media_type="audio/wav")

    return api
