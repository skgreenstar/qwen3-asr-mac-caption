"""Natural Korean transcript and speaker-turn formatting."""

from __future__ import annotations

import re
from typing import Any
import unicodedata


_SPACE = re.compile(r"\s+")
_MISSING_SENTENCE_SPACE = re.compile(r"(?<=[.!?。！？])(?=[가-힣A-Za-z])")
_REPEATED_COMPOUND_PREFIX = re.compile(r"\b([가-힣]{3,})\s+\1([가-힣]+)\b")
_REPEATED_WORD = re.compile(r"\b([가-힣]{3,}|[A-Za-z][A-Za-z0-9_-]{2,})\s+\1\b", re.IGNORECASE)
_REPEATED_BOUNDARY_SYLLABLE = re.compile(r"([가-힣]{2,})([가-힣])\s+\2(?=\s)")
_SPLIT_KOREAN_PARTICLE = re.compile(
    r"\b([가-힣]+)\s+(는|은|을|를|이|가|에|의|와|과|로|으로|도|만|부터|까지)(?=\s|[,.!?]|$)"
)
_SPLIT_KOREAN_VERB = re.compile(r"\b([가-힣]+(?<![고게]))\s+(하는|되는)(?=\s|[,.!?]|$)")
_KOREAN_TERMINAL = re.compile(
    r"(?:습니다|입니다|겠습니다|합니다|됩니다|있습니다|없습니다|했습니다|됐습니다|"
    r"[어아]요|예요|이에요|죠|네요|군요|"
    r"까요|세요|거예요|겁니다|맞아요|아니에요|있어요|없어요)$"
)


def naturalize_text(text: str) -> str:
    """Repair spacing artifacts introduced while joining streaming chunks."""
    text = _SPACE.sub(" ", text.strip())
    return _MISSING_SENTENCE_SPACE.sub(" ", text)


def naturalize_live_text(text: str) -> str:
    """Join false periods emitted at streaming chunk boundaries."""
    text = naturalize_text(text)
    # Qwen streaming chunks can repeat a full word, the beginning of a
    # compound, or the last syllable from the previous chunk.
    for _ in range(2):
        text = _REPEATED_COMPOUND_PREFIX.sub(r"\1\2", text)
        text = _REPEATED_WORD.sub(r"\1", text)
        text = _REPEATED_BOUNDARY_SYLLABLE.sub(r"\1\2", text)
        text = _SPLIT_KOREAN_PARTICLE.sub(r"\1\2", text)
        text = _SPLIT_KOREAN_VERB.sub(r"\1\2", text)
    parts = text.split(".")
    if len(parts) == 1:
        return text
    output: list[str] = []
    for index, part in enumerate(parts):
        clean = part.strip()
        if not clean:
            continue
        is_last = index == len(parts) - 1
        if is_last:
            output.append(clean)
            continue
        last_word = clean.rsplit(" ", 1)[-1]
        separator = ". " if _KOREAN_TERMINAL.search(last_word) else " "
        output.append(clean + separator)
    return "".join(output).strip()


def _display_columns(text: str) -> int:
    """Approximate rendered width using terminal-style East Asian columns."""
    return sum(2 if unicodedata.east_asian_width(char) in {"W", "F", "A"} else 1 for char in text)


def wrap_caption_lines(text: str, max_columns: int) -> tuple[str, ...]:
    """Wrap Korean captions on word boundaries and avoid a tiny orphan tail."""
    if max_columns < 8:
        raise ValueError("max_columns must be at least 8")
    words = naturalize_text(text).split()
    if not words:
        return ()

    lines: list[list[str]] = []
    current: list[str] = []
    for word in words:
        candidate = " ".join((*current, word))
        if current and _display_columns(candidate) > max_columns:
            lines.append(current)
            current = [word]
        else:
            current.append(word)
    if current:
        lines.append(current)

    # If the final line is only a very short word, move one word from the
    # previous line when both resulting lines still fit. This looks much more
    # natural on a centered presentation caption.
    if len(lines) >= 2:
        previous = lines[-2]
        final = lines[-1]
        while len(previous) > 1 and _display_columns(" ".join(final)) < max_columns * 0.35:
            moved = previous[-1]
            proposed_final = [moved, *final]
            if _display_columns(" ".join(proposed_final)) > max_columns:
                break
            previous.pop()
            final.insert(0, moved)

    return tuple(" ".join(line) for line in lines)


def merge_speaker_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge adjacent spans from the same speaker into readable turns."""
    speaker_names: dict[str, str] = {}
    turns: list[dict[str, Any]] = []

    for segment in segments:
        raw_speaker = str(segment.get("speaker", "unknown"))
        if raw_speaker not in speaker_names:
            speaker_names[raw_speaker] = f"화자 {len(speaker_names) + 1}"
        text = naturalize_text(str(segment.get("text", "")))
        if not text:
            continue
        start = float(segment.get("start", 0.0))
        end = float(segment.get("end", start))
        speaker = speaker_names[raw_speaker]

        if turns and turns[-1]["speaker"] == speaker and start - turns[-1]["end"] <= 1.5:
            turns[-1]["end"] = end
            turns[-1]["text"] = naturalize_text(f"{turns[-1]['text']} {text}")
        else:
            turns.append({"speaker": speaker, "start": start, "end": end, "text": text})
    return turns


def speaker_transcript(turns: list[dict[str, Any]]) -> str:
    return "\n\n".join(f"{turn['speaker']}: {turn['text']}" for turn in turns)
