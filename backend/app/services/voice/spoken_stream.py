"""Incremental extraction of speakable sentences from a streaming LLM reply.

The live voice persona replies in ``<emotion>/<voice_text>/<chat_text>`` tags; only
the ``<voice_text>`` part is spoken. While the model streams, this aggregator pulls
complete sentences out of the (possibly still-open) ``<voice_text>`` region so the
caller can synthesize and play them one at a time — letting Raghvi start speaking
as the reply loads instead of after it finishes.

Translate mode has no tags: the whole output is spoken, so pass ``use_tags=False``.
"""

import re

# Hindi danda (।॥) and Latin terminators, plus newlines, end a spoken sentence.
_SENTENCE_END = re.compile(r"[।॥.!?\n]+")
_VOICE_OPEN = re.compile(r"<voice_text>", re.IGNORECASE)
_VOICE_CLOSE = re.compile(r"</voice_text>", re.IGNORECASE)


class SpokenSentenceStreamer:
    """Feed streamed text deltas; get back complete spoken sentences as they form."""

    def __init__(self, use_tags: bool = True) -> None:
        self.use_tags = use_tags
        self.raw = ""
        self._flushed_len = 0  # chars of the spoken region already emitted

    def _spoken_region(self) -> tuple[str, bool]:
        """Return (spoken text produced so far, whether the region is closed)."""
        if not self.use_tags:
            return self.raw, False
        m_open = _VOICE_OPEN.search(self.raw)
        if not m_open:
            return "", False
        start = m_open.end()
        m_close = _VOICE_CLOSE.search(self.raw, start)
        if m_close:
            return self.raw[start : m_close.start()], True
        return self.raw[start:], False

    def feed(self, delta: str) -> list[str]:
        """Append a streamed delta and return any newly-complete spoken sentences."""
        if not delta:
            return []
        self.raw += delta
        spoken, _closed = self._spoken_region()
        pending = spoken[self._flushed_len :]

        out: list[str] = []
        last = 0
        for match in _SENTENCE_END.finditer(pending):
            segment = pending[last : match.end()].strip()
            if segment:
                out.append(segment)
            last = match.end()
        if last:
            self._flushed_len += last
        return out

    def finalize(self) -> list[str]:
        """Flush any trailing spoken text that had no terminating punctuation."""
        spoken, _closed = self._spoken_region()
        remainder = spoken[self._flushed_len :].strip()
        self._flushed_len = len(spoken)
        return [remainder] if remainder else []

    @property
    def full_spoken(self) -> str:
        """The complete spoken text seen so far (region contents, trimmed)."""
        return self._spoken_region()[0].strip()
