"""Incremental sentence segmentation for Korean live captions."""

from __future__ import annotations

from dataclasses import dataclass
import re


_SENTENCE_END = re.compile(r"[.!?。！？]+(?:[\"'”’)]*)")
_KOREAN_TERMINAL = re.compile(
    r"(?:습니다|입니다|겠습니다|합니다|됩니다|있습니다|없습니다|했습니다|됐습니다|"
    r"[어아]요|예요|이에요|죠|네요|군요|"
    r"까요|세요|거예요|겁니다|맞아요|아니에요|있어요|없어요|네|예|아니요|맞습니다|"
    r"그렇습니다)$"
)


@dataclass(frozen=True)
class SentenceUpdate:
    sentences: tuple[str, ...]
    remainder: str


class SentenceSegmenter:
    """Commit complete sentences from a monotonically growing ASR prefix.

    Punctuation is preferred. If punctuation is missing for a long stretch,
    a whitespace boundary is used so a single subtitle line cannot grow
    indefinitely.
    """

    def __init__(self, max_chars: int = 72) -> None:
        if max_chars < 20:
            raise ValueError("max_chars must be at least 20")
        self.max_chars = max_chars
        self.committed_chars = 0

    def update(
        self,
        stable_text: str,
        *,
        final: bool = False,
        silence_boundary: bool = False,
    ) -> SentenceUpdate:
        if len(stable_text) < self.committed_chars:
            # A defensive reset. The upstream stable prefix should be monotonic.
            self.committed_chars = 0

        pending = stable_text[self.committed_chars :]
        sentences: list[str] = []
        consumed = 0

        while pending:
            punct = self._find_reliable_end(pending)
            if punct:
                end = punct.end()
                sentence = pending[:end].strip()
                if sentence:
                    sentences.append(sentence)
                consumed += end
                pending = pending[end:].lstrip()
                consumed += len(stable_text[self.committed_chars + consumed :]) - len(
                    stable_text[self.committed_chars + consumed :].lstrip()
                )
                continue

            if len(pending) >= self.max_chars:
                cut = pending.rfind(" ", 0, self.max_chars + 1)
                if cut < self.max_chars // 2:
                    cut = self.max_chars
                sentence = pending[:cut].strip()
                if sentence:
                    sentences.append(sentence)
                consumed += cut
                pending = pending[cut:].lstrip()
                consumed += len(stable_text[self.committed_chars + consumed :]) - len(
                    stable_text[self.committed_chars + consumed :].lstrip()
                )
                continue
            break

        if silence_boundary and pending.strip() and self._has_terminal_ending(pending):
            sentences.append(pending.strip())
            consumed = len(stable_text) - self.committed_chars
            pending = ""

        if final and pending.strip():
            sentences.append(pending.strip())
            consumed = len(stable_text) - self.committed_chars
            pending = ""

        self.committed_chars += consumed
        return SentenceUpdate(tuple(sentences), pending.strip())

    @staticmethod
    def _has_terminal_ending(text: str) -> bool:
        stripped = re.sub(r"[.!?。！？\"'”’)]*$", "", text.strip())
        if not stripped:
            return False
        if not re.search(r"[가-힣]", stripped):
            return True
        return bool(_KOREAN_TERMINAL.search(stripped.rsplit(" ", 1)[-1]))

    @classmethod
    def _find_reliable_end(cls, text: str) -> re.Match[str] | None:
        for match in _SENTENCE_END.finditer(text):
            if cls._has_terminal_ending(text[: match.end()]):
                return match
        return None
