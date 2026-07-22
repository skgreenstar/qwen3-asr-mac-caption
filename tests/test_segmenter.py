import numpy as np

from qwen_caption.segmenter import SentenceSegmenter
from qwen_caption.cli import _merge_tail_text
from qwen_caption.formatting import (
    merge_speaker_segments,
    naturalize_live_text,
    naturalize_text,
    speaker_transcript,
    wrap_caption_lines,
)
from qwen_caption.vad import SileroVadGate


class FakeVadModel:
    def __init__(self, probabilities: list[float]) -> None:
        self.probabilities = iter(probabilities)

    def reset_states(self) -> None:
        pass

    def __call__(self, frame, sample_rate: int):
        del frame, sample_rate
        return np.array(next(self.probabilities), dtype=np.float32)


def test_commits_korean_sentences_incrementally() -> None:
    segmenter = SentenceSegmenter()
    first = segmenter.update("안녕하세요. 오늘 회의는")
    second = segmenter.update("안녕하세요. 오늘 회의는 세 시입니다!")

    assert first.sentences == ("안녕하세요.",)
    assert first.remainder == "오늘 회의는"
    assert second.sentences == ("오늘 회의는 세 시입니다!",)
    assert second.remainder == ""


def test_keeps_incomplete_text_until_final() -> None:
    segmenter = SentenceSegmenter()
    update = segmenter.update("마침표가 없는 마지막 발화")
    final = segmenter.update("마침표가 없는 마지막 발화", final=True)

    assert update.sentences == ()
    assert final.sentences == ("마침표가 없는 마지막 발화",)


def test_does_not_finalize_false_chunk_period_until_terminal_ending() -> None:
    segmenter = SentenceSegmenter()
    first = segmenter.update("제가 말씀드리는. 윤경을 명확히 이번.")
    second = segmenter.update("제가 말씀드리는. 윤경을 명확히 이번. 주까지 하고 끝이 없어요.")

    assert first.sentences == ()
    assert second.sentences == ("제가 말씀드리는. 윤경을 명확히 이번. 주까지 하고 끝이 없어요.",)


def test_finalizes_terminal_ending_on_silence_boundary() -> None:
    segmenter = SentenceSegmenter()
    update = segmenter.update("이번 주까지 진행하겠습니다", silence_boundary=True)

    assert update.sentences == ("이번 주까지 진행하겠습니다",)


def test_breaks_long_unpunctuated_caption() -> None:
    segmenter = SentenceSegmenter(max_chars=20)
    update = segmenter.update("하나 둘 셋 넷 다섯 여섯 일곱 여덟 아홉 열")

    assert update.sentences
    assert len(update.sentences[0]) <= 20


def test_rejects_too_small_line_limit() -> None:
    try:
        SentenceSegmenter(max_chars=19)
    except ValueError as exc:
        assert "at least 20" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_merges_overlapping_refined_tail() -> None:
    assert _merge_tail_text("오늘 회의는 세 시", "세 시에 시작합니다.") == (
        "오늘 회의는 세 시에 시작합니다."
    )


def test_does_not_duplicate_tail_already_in_prefix() -> None:
    assert _merge_tail_text("안녕하세요.", "안녕하세요.") == "안녕하세요."


def test_naturalizes_streaming_chunk_spacing() -> None:
    assert naturalize_text("하지 마세요.그거는.네.  포인트가 많아.") == (
        "하지 마세요. 그거는. 네. 포인트가 많아."
    )


def test_joins_false_streaming_fragment_periods() -> None:
    text = "제가 말씀드리는. 윤경을 명확히 이번. 주까지 하고 끝이 없어요. 네."
    assert naturalize_live_text(text) == (
        "제가 말씀드리는 윤경을 명확히 이번 주까지 하고 끝이 없어요. 네"
    )


def test_removes_streaming_boundary_repetitions() -> None:
    text = (
        "제가 자주 사용하고 고 제가 직원으로 재직하고 있는 "
        "데이터브릭스라고 하는 플랫폼 플랫폼 사용법과 데이터 데이터브릭스 워크스페이스"
    )
    assert naturalize_live_text(text) == (
        "제가 자주 사용하고 제가 직원으로 재직하고 있는 "
        "데이터브릭스라고 하는 플랫폼 사용법과 데이터브릭스 워크스페이스"
    )


def test_repairs_korean_words_split_at_chunk_boundary() -> None:
    text = "직원으로 재직하고 있 는 데이터브릭스 사용법을 설명 하는 영상입니다."
    assert naturalize_live_text(text) == (
        "직원으로 재직하고 있는 데이터브릭스 사용법을 설명하는 영상입니다."
    )


def test_wraps_caption_by_korean_display_width_without_splitting_words() -> None:
    lines = wrap_caption_lines(
        "데이터브릭스 레이크하우스 화면에서 새로운 노트북을 생성할 수 있습니다.",
        max_columns=24,
    )

    assert lines == (
        "데이터브릭스",
        "레이크하우스 화면에서",
        "새로운 노트북을 생성할",
        "수 있습니다.",
    )


def test_balances_short_caption_tail() -> None:
    lines = wrap_caption_lines("하나 둘 셋 넷 다섯 여섯 일곱 여덟 아홉", max_columns=14)

    assert len(lines[-1].split()) > 1


def test_merges_adjacent_speaker_segments() -> None:
    turns = merge_speaker_segments(
        [
            {"speaker": "SPEAKER_00", "start": 0.0, "end": 1.2, "text": "안녕하세요."},
            {"speaker": "SPEAKER_00", "start": 1.3, "end": 2.0, "text": "시작하겠습니다."},
            {"speaker": "SPEAKER_01", "start": 2.2, "end": 3.0, "text": "네."},
        ]
    )

    assert turns == [
        {
            "speaker": "화자 1",
            "start": 0.0,
            "end": 2.0,
            "text": "안녕하세요. 시작하겠습니다.",
        },
        {"speaker": "화자 2", "start": 2.2, "end": 3.0, "text": "네."},
    ]
    assert speaker_transcript(turns) == ("화자 1: 안녕하세요. 시작하겠습니다.\n\n화자 2: 네.")


def test_vad_drops_silence_and_keeps_speech_with_preroll() -> None:
    vad = SileroVadGate(
        threshold=0.5,
        pre_roll_ms=64,
        hangover_ms=64,
        model=FakeVadModel([0.1, 0.1, 0.9]),
    )
    silence = np.zeros(512, dtype=np.float32)
    speech = np.full(512, 0.04, dtype=np.float32)

    assert vad.push(silence) == ()
    assert vad.push(silence) == ()
    output = vad.push(speech)

    assert len(output) == 3
    assert np.array_equal(output[-1], speech)


def test_vad_stops_passing_long_silence() -> None:
    vad = SileroVadGate(
        threshold=0.5,
        pre_roll_ms=32,
        hangover_ms=64,
        model=FakeVadModel([0.9, 0.1, 0.1, 0.1]),
    )
    speech = np.full(512, 0.04, dtype=np.float32)
    silence = np.zeros(512, dtype=np.float32)

    assert vad.push(speech)
    assert vad.push(silence)
    assert vad.push(silence)
    assert vad.push(silence) == ()
