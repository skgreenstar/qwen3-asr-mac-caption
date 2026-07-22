from __future__ import annotations

import json
from types import ModuleType, SimpleNamespace

import numpy as np

from qwen_caption import cli


class FakeInputStream:
    def __init__(self, *, callback, **kwargs):
        del kwargs
        self.callback = callback

    def __enter__(self):
        audio = np.ones((16_000, 1), dtype=np.float32) * 0.05
        self.callback(audio, len(audio), None, None)
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class FakeVad:
    instance = None

    def __init__(self, threshold, hangover_ms=700):
        self.threshold = threshold
        self.hangover_ms = hangover_ms
        self.active = False
        self.last_probability = 0.9
        self.dropped_frames = 0
        FakeVad.instance = self

    def push(self, block):
        self.active = True
        return (block,)

    def flush(self):
        self.active = False
        return ()


class FakeSession:
    instance = None

    def __init__(self, model):
        del model
        self.feed_calls = 0
        self.transcribe_calls = []
        FakeSession.instance = self

    def init_streaming(self, **kwargs):
        del kwargs
        return SimpleNamespace(
            text="",
            stable_text="",
            language=None,
            buffer=np.array([], dtype=np.float32),
            audio_accum=np.array([], dtype=np.float32),
            chunk_size_samples=32_000,
            enable_tail_refine=False,
        )

    def feed_audio(self, audio, state):
        del audio
        self.feed_calls += 1
        return state

    def finish_streaming(self, state):
        return state

    def transcribe(self, audio, **kwargs):
        self.transcribe_calls.append((audio.copy(), kwargs))
        return SimpleNamespace(text="두 사람이 대화합니다.", language="Korean")


def test_ambient_profile_balanced_uses_streaming(
    monkeypatch, tmp_path
):
    """ambient + balanced now uses streaming (not utterance) mode."""
    sounddevice = ModuleType("sounddevice")
    sounddevice.InputStream = FakeInputStream
    sounddevice.query_devices = lambda: []
    mlx = ModuleType("mlx_qwen3_asr")
    mlx.Session = FakeSession
    monkeypatch.setitem(__import__("sys").modules, "sounddevice", sounddevice)
    monkeypatch.setitem(__import__("sys").modules, "mlx_qwen3_asr", mlx)
    monkeypatch.setattr(cli, "_validate_runtime", lambda: None)
    monkeypatch.setattr(cli, "SileroVadGate", FakeVad)

    args = cli.build_parser().parse_args(
        [
            "--source",
            "mic",
            "--speech-profile",
            "ambient",
            "--duration",
            "0.05",
            "--plain",
            "--no-warmup",
            "--save-audio",
            "--output-dir",
            str(tmp_path),
        ]
    )
    assert cli.run(args) == 0

    session = FakeSession.instance
    assert session is not None
    # balanced mode is now streaming: feed_audio is called, not transcribe per utterance
    assert session.feed_calls > 0
    result = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert result["metadata"]["recognition_mode"] == "streaming"
    assert result["metadata"]["quality_mode"] == "balanced"


def test_max_quality_adds_longer_hangover_and_final_refine(monkeypatch, tmp_path):
    sounddevice = ModuleType("sounddevice")
    sounddevice.InputStream = FakeInputStream
    sounddevice.query_devices = lambda: []
    mlx = ModuleType("mlx_qwen3_asr")
    mlx.Session = FakeSession
    monkeypatch.setitem(__import__("sys").modules, "sounddevice", sounddevice)
    monkeypatch.setitem(__import__("sys").modules, "mlx_qwen3_asr", mlx)
    monkeypatch.setattr(cli, "_validate_runtime", lambda: None)
    monkeypatch.setattr(cli, "SileroVadGate", FakeVad)

    args = cli.build_parser().parse_args(
        [
            "--source",
            "mic",
            "--speech-profile",
            "ambient",
            "--quality-mode",
            "max",
            "--duration",
            "0.05",
            "--plain",
            "--no-warmup",
            "--save-audio",
            "--output-dir",
            str(tmp_path),
        ]
    )
    assert cli.run(args) == 0

    session = FakeSession.instance
    assert session is not None
    assert len(session.transcribe_calls) == 2
    assert FakeVad.instance is not None
    # hangover is now unified to 700ms across all modes
    assert FakeVad.instance.hangover_ms == 700
    result = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert result["metadata"]["quality_mode"] == "max"
    assert result["metadata"]["final_refine"] is True
