"""Stateful Silero VAD gate for live microphone audio."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class SileroVadGate:
    """Pass speech frames with pre-roll/hangover and discard long silence."""

    threshold: float = 0.5
    sample_rate: int = 16_000
    pre_roll_ms: int = 300
    hangover_ms: int = 700
    model: Any = None
    frame_samples: int = 512
    active: bool = False
    silence_frames: int = 0
    speech_frames: int = 0
    dropped_frames: int = 0
    last_probability: float = 0.0
    _pending: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float32))
    _pre_roll: deque[np.ndarray] = field(default_factory=deque)

    def __post_init__(self) -> None:
        if not 0.0 < self.threshold < 1.0:
            raise ValueError("threshold must be between 0 and 1")
        if self.sample_rate != 16_000:
            raise ValueError("Silero live gate currently requires 16 kHz audio")
        self._pre_roll = deque(maxlen=max(1, round(self.pre_roll_ms / 32)))
        self._hangover_frames = max(1, round(self.hangover_ms / 32))
        if self.model is None:
            from silero_vad import load_silero_vad

            self.model = load_silero_vad()
        if hasattr(self.model, "reset_states"):
            self.model.reset_states()

    def _probability(self, frame: np.ndarray) -> float:
        import torch

        with torch.inference_mode():
            return float(self.model(torch.from_numpy(frame), self.sample_rate).item())

    def _gate_frame(self, frame: np.ndarray) -> tuple[np.ndarray, ...]:
        self.last_probability = self._probability(frame)
        is_speech = self.last_probability >= self.threshold

        if not self.active:
            if not is_speech:
                self._pre_roll.append(frame)
                self.dropped_frames += 1
                return ()
            self.active = True
            self.silence_frames = 0
            output = tuple(self._pre_roll) + (frame,)
            self._pre_roll.clear()
            self.speech_frames += len(output)
            return output

        if is_speech:
            self.silence_frames = 0
        else:
            self.silence_frames += 1
            if self.silence_frames >= self._hangover_frames:
                self.active = False
                self.silence_frames = 0
                self._pre_roll.append(frame)
        self.speech_frames += 1
        return (frame,)

    def push(self, block: np.ndarray) -> tuple[np.ndarray, ...]:
        block = np.asarray(block, dtype=np.float32).reshape(-1)
        if block.size:
            self._pending = np.concatenate((self._pending, block))
        output: list[np.ndarray] = []
        while len(self._pending) >= self.frame_samples:
            frame = self._pending[: self.frame_samples]
            self._pending = self._pending[self.frame_samples :]
            output.extend(self._gate_frame(frame))
        return tuple(output)

    def flush(self) -> tuple[np.ndarray, ...]:
        if not self._pending.size:
            return ()
        valid = len(self._pending)
        frame = np.pad(self._pending, (0, self.frame_samples - valid))
        self._pending = np.array([], dtype=np.float32)
        return tuple(chunk[:valid] for chunk in self._gate_frame(frame) if chunk.size)
