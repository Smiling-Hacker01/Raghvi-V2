"""Build voice adapter from application settings."""

import logging

from app.core.config import get_settings
from app.services.voice.fallback_adapter import VoiceProviderFallbackAdapter

logger = logging.getLogger(__name__)


def build_voice_adapter(
    provider_names: list[str] | None = None,
) -> VoiceProviderFallbackAdapter:
    """
    Build voice adapter from application settings.

    Reads provider priority from config and creates fallback adapter. Pass an explicit
    ``provider_names`` list to build a tailored chain (e.g. per subscription tier) instead
    of the global config priority.
    """
    settings = get_settings()

    if provider_names is None:
        # Parse provider priority from config
        provider_names = [
            name.strip() for name in settings.voice_provider_priority.split(",") if name.strip()
        ]

        if not provider_names:
            provider_names = ["edge_tts", "elevenlabs", "cartesia", "deepgram", "coqui_xtts"]
            logger.warning(f"No provider priority configured, using default: {provider_names}")
        elif "edge_tts" not in provider_names:
            provider_names.insert(0, "edge_tts")

    # Build provider configs
    provider_configs = []

    for name in provider_names:
        if name == "elevenlabs":
            if settings.elevenlabs_api_key:
                provider_configs.append(
                    {
                        "name": "elevenlabs",
                        "config": {
                            "api_key": settings.elevenlabs_api_key,
                            "model_id": settings.elevenlabs_model_id,
                        },
                    }
                )
            else:
                logger.info("ElevenLabs API key not configured, skipping")

        elif name == "cartesia":
            if settings.cartesia_api_key:
                provider_configs.append(
                    {
                        "name": "cartesia",
                        "config": {
                            "api_key": settings.cartesia_api_key,
                            "model_id": settings.cartesia_model_id,
                        },
                    }
                )
            else:
                logger.info("Cartesia API key not configured, skipping")

        elif name == "deepgram":
            if settings.deepgram_api_key:
                provider_configs.append(
                    {
                        "name": "deepgram",
                        "config": {
                            "api_key": settings.deepgram_api_key,
                            "model": settings.deepgram_model,
                        },
                    }
                )
            else:
                logger.info("Deepgram API key not configured, skipping")

        elif name == "nvidia":
            if settings.nvidia_api_key:
                provider_configs.append(
                    {
                        "name": "nvidia",
                        "config": {
                            "api_key": settings.nvidia_api_key,
                            "model": settings.nvidia_model,
                        },
                    }
                )
            else:
                logger.info("NVIDIA API key not configured, skipping")

        elif name == "edge_tts":
            provider_configs.append(
                {
                    "name": "edge_tts",
                    "config": {
                        "hindi_voice": "hi-IN-SwaraNeural",
                        "english_voice": "en-IN-NeerjaNeural",
                        "rate": "-12%",
                    },
                }
            )

        elif name == "indicf5":
            provider_configs.append(
                {
                    "name": "indicf5",
                    "config": {
                        "endpoint_url": settings.indicf5_endpoint_url,
                        "model_id": settings.indicf5_model_id,
                    },
                }
            )

        elif name == "coqui":
            provider_configs.append({"name": "coqui", "config": {}})

        elif name == "coqui_xtts":
            provider_configs.append(
                {
                    "name": "coqui_xtts",
                    "config": {
                        "endpoint_url": settings.coqui_endpoint_url,
                        "model_name": settings.coqui_model_name,
                    },
                }
            )

        else:
            logger.warning(f"Unknown provider in priority list: {name}")

    if not provider_configs:
        # Fallback to free edge_tts or local Coqui XTTS
        logger.warning("No API keys configured, falling back to free edge_tts")
        provider_configs.append(
            {
                "name": "edge_tts",
                "config": {
                    "hindi_voice": "hi-IN-SwaraNeural",
                    "english_voice": "en-IN-NeerjaNeural",
                    "rate": "-12%",
                },
            }
        )

    logger.info(
        f"Building voice adapter with {len(provider_configs)} providers: "
        f"{[c['name'] for c in provider_configs]}"
    )

    return VoiceProviderFallbackAdapter(provider_configs)


# Global adapter instance (lazy loaded)
_voice_adapter: VoiceProviderFallbackAdapter | None = None


def get_voice_adapter() -> VoiceProviderFallbackAdapter:
    """Get or create global voice adapter instance."""
    global _voice_adapter

    if _voice_adapter is None:
        _voice_adapter = build_voice_adapter()

    return _voice_adapter


def reset_voice_adapter() -> None:
    """Reset global voice adapter (useful for testing or config changes)."""
    global _voice_adapter
    _voice_adapter = None


def build_tiered_voice_adapter(is_premium: bool) -> VoiceProviderFallbackAdapter:
    """Voice adapter chosen by subscription tier.

    Paid users get ElevenLabs (premium cloned voice) with edge_tts as a safety net if
    ElevenLabs errors or runs out of credits; free users get edge_tts only.
    """
    settings = get_settings()
    if is_premium and settings.elevenlabs_api_key:
        return build_voice_adapter(["elevenlabs", "edge_tts"])
    return build_voice_adapter(["edge_tts"])


def voice_id_for_tier(is_premium: bool) -> str:
    """Pick the voice id matching the tier's provider (ElevenLabs clone vs free Hindi)."""
    settings = get_settings()
    if is_premium and settings.elevenlabs_api_key and settings.elevenlabs_voice_id:
        return settings.elevenlabs_voice_id
    return "hi-IN-SwaraNeural"
