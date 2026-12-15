"""Unit tests for the streaming spoken-sentence aggregator."""

from app.services.voice.spoken_stream import SpokenSentenceStreamer


def _feed_all(streamer: SpokenSentenceStreamer, deltas: list[str]) -> list[str]:
    out: list[str] = []
    for d in deltas:
        out.extend(streamer.feed(d))
    out.extend(streamer.finalize())
    return out


def test_extracts_sentences_from_voice_tag_across_chunks():
    s = SpokenSentenceStreamer(use_tags=True)
    deltas = [
        "<emotion>happy</emotion><voice_text>",
        "नमस्ते! ",
        "मैं राघवी ",
        "हूँ। कैसे ",
        "हो?",
        "</voice_text><chat_text>Hi! I'm Raghvi.</chat_text>",
    ]
    sentences = _feed_all(s, deltas)
    assert sentences == ["नमस्ते!", "मैं राघवी हूँ।", "कैसे हो?"]
    # chat_text must NOT be spoken
    assert "Raghvi" not in " ".join(sentences)
    assert s.full_spoken == "नमस्ते! मैं राघवी हूँ। कैसे हो?"


def test_nothing_emitted_before_voice_tag_opens():
    s = SpokenSentenceStreamer(use_tags=True)
    assert s.feed("<emotion>warm</emotion>") == []
    assert s.feed("<voice_text>अच्छा।") == ["अच्छा।"]


def test_translate_mode_speaks_everything_without_tags():
    s = SpokenSentenceStreamer(use_tags=False)
    out = _feed_all(s, ["मैं ठीक ", "हूँ। तुम ", "सुनाओ।"])
    assert out == ["मैं ठीक हूँ।", "तुम सुनाओ।"]


def test_finalize_flushes_trailing_unterminated_text():
    s = SpokenSentenceStreamer(use_tags=True)
    s.feed("<voice_text>अरे यार")  # no terminator
    assert s.feed("") == []
    assert s.finalize() == ["अरे यार"]


def test_no_duplicate_emission_on_repeated_feed():
    s = SpokenSentenceStreamer(use_tags=True)
    first = s.feed("<voice_text>एक। ")
    second = s.feed("दो। ")
    assert first == ["एक।"]
    assert second == ["दो।"]
    assert s.finalize() == []
