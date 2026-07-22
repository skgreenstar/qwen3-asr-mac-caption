"""Microphone CLI for accuracy-first Qwen3-ASR captions on Apple Silicon."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
import platform
import queue
import struct
import subprocess
import sys
import threading
import time
from typing import Any
import wave

import numpy as np

from .formatting import (
    merge_speaker_segments,
    naturalize_live_text,
    naturalize_text,
    speaker_transcript,
)
from .segmenter import SentenceSegmenter
from .vad import SileroVadGate


MODEL_ID = "Qwen/Qwen3-ASR-1.7B"
SAMPLE_RATE = 16_000


@dataclass(frozen=True)
class Caption:
    index: int
    emitted_at_sec: float
    text: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qwen-caption",
        description="Qwen3-ASR-1.7B accuracy-first Korean live captions for Apple Silicon",
    )
    parser.add_argument("--model", default=MODEL_ID, help="Hugging Face model ID or local path")
    parser.add_argument("--language", default="Korean", help="Forced ASR language")
    parser.add_argument("--context", default="", help="Space-separated domain vocabulary hints")
    parser.add_argument(
        "--context-file",
        type=Path,
        action="append",
        help="UTF-8 vocabulary file; repeat to combine multiple dictionaries",
    )
    parser.add_argument("--device", help="Microphone name or numeric device index")
    parser.add_argument(
        "--source",
        choices=["mic", "system", "mixed"],
        default="mic",
        help="Audio input: microphone, Mac app audio, or both (default: mic)",
    )
    parser.add_argument(
        "--mixed-mode",
        choices=["auto", "sum"],
        default="auto",
        help="mixed input policy: echo-safe auto switching or raw sum",
    )
    parser.add_argument(
        "--speech-profile",
        choices=["primary", "ambient"],
        default="primary",
        help="primary speaker accuracy or quiet surrounding conversation",
    )
    parser.add_argument(
        "--quality-mode",
        choices=["fast", "balanced", "max"],
        help="caption latency/accuracy policy (profile-based default)",
    )
    parser.add_argument("--list-devices", action="store_true", help="List audio devices and exit")
    parser.add_argument("--duration", type=float, help="Stop automatically after N seconds")
    parser.add_argument("--chunk-sec", type=float, help="Decode chunk seconds (profile default)")
    parser.add_argument("--max-context-sec", type=float, default=30.0)
    parser.add_argument("--max-line-chars", type=int, default=72)
    parser.add_argument(
        "--vad-threshold",
        type=float,
        help="Silero speech probability threshold (profile default)",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("transcripts"))
    parser.add_argument(
        "--diarize",
        action="store_true",
        help="After capture, create speaker-labelled transcript (offline second pass)",
    )
    parser.add_argument("--num-speakers", type=int, help="Known number of speakers")
    parser.add_argument("--min-speakers", type=int, default=1, help="Auto-detection lower bound")
    parser.add_argument("--max-speakers", type=int, default=20, help="Auto-detection upper bound")
    parser.add_argument(
        "--no-final-refine",
        action="store_true",
        help="Skip whole-recording accuracy pass after capture",
    )
    parser.add_argument("--save-audio", action="store_true", help="Keep captured WAV file")
    parser.add_argument("--no-warmup", action="store_true", help="Skip model compilation warmup step")
    parser.add_argument("--plain", action="store_true", help="Disable Rich live screen")
    return parser


def _normalize_device(value: str | None) -> str | int | None:
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return value


def _load_context(args: argparse.Namespace) -> str:
    values = [args.context.strip()]
    for context_file in args.context_file or []:
        values.append(context_file.read_text(encoding="utf-8").strip())
    return " ".join(value for value in values if value)


def _validate_runtime() -> None:
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise RuntimeError("This PoC requires an Apple Silicon Mac (arm64 macOS).")


def _capture_helper_path() -> Path:
    if getattr(sys, "frozen", False):
        bundle_root = Path(getattr(sys, "_MEIPASS"))
        binary = bundle_root / "native" / "qwen-system-audio-capture"
        if not binary.exists():
            raise RuntimeError("The packaged ScreenCaptureKit helper is missing.")
        return binary
    root = Path(__file__).resolve().parents[2]
    source = root / "native" / "system_audio_capture.swift"
    binary = root / ".build" / "qwen-system-audio-capture"
    module_cache = root / ".build" / "module-cache"
    if binary.exists() and binary.stat().st_mtime >= source.stat().st_mtime:
        return binary
    binary.parent.mkdir(parents=True, exist_ok=True)
    module_cache.mkdir(parents=True, exist_ok=True)
    print("ScreenCaptureKit 오디오 헬퍼 빌드 중…", file=sys.stderr)
    try:
        subprocess.run(
            [
                "swiftc",
                str(source),
                "-O",
                "-module-cache-path",
                str(module_cache),
                "-target",
                "arm64-apple-macosx15.0",
                "-framework",
                "ScreenCaptureKit",
                "-framework",
                "AVFoundation",
                "-framework",
                "CoreMedia",
                "-o",
                str(binary),
            ],
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f"ScreenCaptureKit helper build failed: {exc}") from exc
    return binary


def _read_exact(stream: Any, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def _start_system_capture(
    source: str,
    mixed_mode: str,
    audio_queue: queue.Queue[np.ndarray],
) -> tuple[subprocess.Popen[bytes], threading.Thread, list[str]]:
    binary = _capture_helper_path()
    process = subprocess.Popen(
        [str(binary), source, mixed_mode],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    ready = process.stderr.readline().decode("utf-8", errors="replace").strip()
    if ready != "READY":
        process.terminate()
        raise RuntimeError(
            "시스템 오디오 캡처를 시작하지 못했습니다. macOS 설정의 "
            "'개인정보 보호 및 보안 → 화면 및 시스템 오디오 녹음' 권한을 확인하세요. "
            f"원인: {ready or 'helper exited before ready'}"
        )

    errors: list[str] = []

    def reader() -> None:
        while True:
            header = _read_exact(process.stdout, 4)
            if len(header) != 4:
                break
            sample_count = struct.unpack("<I", header)[0]
            if sample_count == 0 or sample_count > SAMPLE_RATE * 10:
                errors.append(f"invalid system audio packet: {sample_count}")
                break
            payload = _read_exact(process.stdout, sample_count * 4)
            if len(payload) != sample_count * 4:
                break
            block = np.frombuffer(payload, dtype="<f4").astype(np.float32, copy=True)
            try:
                audio_queue.put(block, timeout=1.0)
            except queue.Full:
                errors.append("system audio queue overflow")

    thread = threading.Thread(target=reader, name="system-audio-reader", daemon=True)
    thread.start()
    return process, thread, errors


def _save_results(
    output_dir: Path,
    started_at: datetime,
    captions: Sequence[Caption],
    final_text: str,
    metadata: dict[str, Any],
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = started_at.strftime("caption-%Y%m%d-%H%M%S")
    text_path = output_dir / f"{stem}.txt"
    json_path = output_dir / f"{stem}.json"
    final_text = naturalize_text(final_text)
    text_path.write_text(final_text + "\n", encoding="utf-8")
    json_path.write_text(
        json.dumps(
            {
                "metadata": metadata,
                "captions": [asdict(caption) for caption in captions],
                "text": final_text.strip(),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return text_path, json_path


def _write_wav(path: Path, audio: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(audio, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm16.tobytes())


def _render_text(captions: Sequence[Caption], partial: str, status: str) -> str:
    committed = " ".join(caption.text for caption in captions)
    body = naturalize_live_text(" ".join(part for part in (committed, partial) if part))
    if not body:
        body = "말씀해 주세요…"
    # Keep the live panel focused on the latest section without exposing raw
    # chunk numbers or forcing every short ASR fragment onto a separate line.
    body = body[-900:]
    return f"{body}\n\n[{status}]"


def _merge_tail_text(prefix: str, tail: str) -> str:
    """Append an offline-refined tail without duplicating overlapping text."""
    prefix = prefix.strip()
    tail = tail.strip()
    if not prefix:
        return tail
    if not tail or tail in prefix:
        return prefix
    if prefix in tail:
        return tail
    max_overlap = min(len(prefix), len(tail))
    for overlap in range(max_overlap, 0, -1):
        if prefix[-overlap:] == tail[:overlap]:
            return prefix + tail[overlap:]
    separator = "" if prefix[-1].isspace() or tail[0].isspace() else " "
    return prefix + separator + tail


def _finish_accuracy(session: Any, state: Any, context: str, language: str) -> Any:
    """Finalize with the loaded 1.7B session, including a voiced-tail retry.

    The upstream generic fallback loses the explicit tokenizer association when
    handed a preloaded model. Doing the rare retry through Session keeps the
    selected 1.7B model/tokenizer pair and avoids an unrelated model download.
    """
    previous_text = state.text
    pending_samples = len(state.buffer)
    tail_rms = float(np.sqrt(np.mean(np.square(state.buffer)))) if pending_samples else 0.0
    refine_window = min(
        len(state.audio_accum),
        int(state.chunk_size_samples + pending_samples),
    )
    refine_audio = state.audio_accum[-refine_window:].copy() if refine_window else None

    state.enable_tail_refine = False
    state = session.finish_streaming(state)

    if state.text == previous_text and tail_rms >= 0.006 and refine_audio is not None:
        refined = session.transcribe(refine_audio, context=context, language=language)
        state.text = _merge_tail_text(previous_text, refined.text)
        state.stable_text = state.text
    return state


def run(args: argparse.Namespace) -> int:
    _validate_runtime()

    import sounddevice as sd

    if args.list_devices:
        print(sd.query_devices())
        return 0

    if args.quality_mode is None:
        args.quality_mode = "balanced" if args.speech_profile == "ambient" else "fast"
    if args.chunk_sec is None:
        if args.quality_mode == "fast":
            args.chunk_sec = 1.0
        elif args.quality_mode == "balanced":
            args.chunk_sec = 1.2
        else:  # max
            args.chunk_sec = 3.0 if args.speech_profile == "ambient" else 2.0
    if args.vad_threshold is None:
        if args.quality_mode == "fast":
            # 빠른 자막: VAD를 더 민감하게 (작은 소리도 감지)
            args.vad_threshold = 0.20 if args.speech_profile == "ambient" else 0.35
        else:
            args.vad_threshold = 0.30 if args.speech_profile == "ambient" else 0.5
    if args.chunk_sec < 0.5:
        raise ValueError("--chunk-sec must be at least 0.5")
    if args.duration is not None and args.duration <= 0:
        raise ValueError("--duration must be positive")
    if args.num_speakers is not None and args.num_speakers < 1:
        raise ValueError("--num-speakers must be at least 1")
    if args.num_speakers is not None and not args.diarize:
        raise ValueError("--num-speakers requires --diarize")
    if args.min_speakers < 1 or args.max_speakers < args.min_speakers:
        raise ValueError("speaker bounds must satisfy 1 <= min <= max")
    if not 0.0 < args.vad_threshold < 1.0:
        raise ValueError("--vad-threshold must be between 0 and 1")
    if args.mixed_mode != "auto" and args.source != "mixed":
        raise ValueError("--mixed-mode is only configurable with --source mixed")

    # Imports are intentionally delayed so --help and --list-devices stay fast.
    from mlx_qwen3_asr import Session

    context = _load_context(args)
    audio_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=600)
    overflow_count = 0

    def audio_callback(
        indata: np.ndarray,
        frames: int,
        time_info: Any,
        status: Any,
    ) -> None:
        nonlocal overflow_count
        del frames, time_info
        if status:
            overflow_count += 1
        try:
            audio_queue.put_nowait(np.asarray(indata[:, 0], dtype=np.float32).copy())
        except queue.Full:
            overflow_count += 1

    print(f"모델 로딩: {args.model}", file=sys.stderr)
    print("첫 실행은 약 3.4 GB 모델 다운로드로 시간이 걸릴 수 있습니다.", file=sys.stderr)
    session = Session(model=args.model)

    if not args.no_warmup:
        print("MLX 컴파일러 워밍업 중…", file=sys.stderr)
        warmup_state = session.init_streaming(
            context=context,
            language=args.language,
            chunk_size_sec=args.chunk_sec,
            max_context_sec=args.max_context_sec,
            sample_rate=SAMPLE_RATE,
            finalization_mode="accuracy",
            endpointing_mode="energy",
        )
        dummy_audio = np.zeros(int(SAMPLE_RATE * args.chunk_sec), dtype=np.float32)
        try:
            _ = session.feed_audio(dummy_audio, warmup_state)
            _ = session.transcribe(dummy_audio, context=context, language=args.language)
        except Exception as exc:
            print(f"워밍업 실패 (무시하고 계속 진행): {exc}", file=sys.stderr)

    state = session.init_streaming(
        context=context,
        language=args.language,
        chunk_size_sec=args.chunk_sec,
        max_context_sec=args.max_context_sec,
        sample_rate=SAMPLE_RATE,
        finalization_mode="accuracy",
        endpointing_mode="energy",
    )

    segmenter = SentenceSegmenter(max_chars=args.max_line_chars)
    captions: list[Caption] = []
    processed_samples = 0
    asr_processed_samples = 0
    recorded_blocks: list[np.ndarray] = []
    asr_blocks: list[np.ndarray] = []
    utterance_mode = args.quality_mode == "max"
    max_quality_mode = args.quality_mode == "max"
    max_utterance_sec = 12
    last_printed_partial = ""
    utterance_blocks: list[np.ndarray] = []
    utterance_texts: list[str] = []
    utterance_samples = 0
    ambient_language: str | None = None
    print("Silero VAD 로딩…", file=sys.stderr)
    vad = SileroVadGate(
        threshold=args.vad_threshold,
        hangover_ms=400 if args.quality_mode == "fast" else (550 if args.quality_mode == "balanced" else 700),
    )
    capture_process: subprocess.Popen[bytes] | None = None
    capture_thread: threading.Thread | None = None
    capture_errors: list[str] = []
    if args.source != "mic":
        if args.device is not None:
            raise ValueError("--device is only valid with --source mic")
        print(f"ScreenCaptureKit 입력 시작: {args.source}", file=sys.stderr)
        capture_process, capture_thread, capture_errors = _start_system_capture(
            args.source, args.mixed_mode, audio_queue
        )
    started_at = datetime.now()
    started_clock = time.monotonic()
    device = _normalize_device(args.device)
    blocksize = int(SAMPLE_RATE * 0.1)

    def process_stable(final: bool = False, silence_boundary: bool = False) -> str:
        nonlocal last_printed_partial
        update = segmenter.update(
            state.text if final else state.stable_text,
            final=final,
            silence_boundary=silence_boundary,
        )
        for sentence in update.sentences:
            sentence = naturalize_live_text(sentence)
            captions.append(
                Caption(
                    index=len(captions) + 1,
                    emitted_at_sec=round(time.monotonic() - started_clock, 3),
                    text=sentence,
                )
            )
            if args.plain:
                print(f"FINAL: {sentence}", flush=True)
        # fast 및 balanced 모드: unstable을 포함한 실시간 state.text 전체를 노출하여 반응성 극대화
        if args.quality_mode in ("fast", "balanced") and not final:
            partial = naturalize_live_text(
                state.text[segmenter.committed_chars:].strip()
            )
        else:
            partial = naturalize_live_text(update.remainder)
        if args.plain:
            if partial != last_printed_partial:
                print(f"PARTIAL: {partial}", flush=True)
                last_printed_partial = partial
        return partial

    def transcribe_ambient_utterance() -> str:
        """Decode one complete far-field utterance instead of tiny streaming chunks."""
        nonlocal utterance_samples, ambient_language
        if not utterance_blocks:
            return ""
        audio = np.concatenate(utterance_blocks)
        utterance_blocks.clear()
        utterance_samples = 0
        # Very short clicks and breath-like fragments are common at a low VAD
        # threshold and are a major source of invented Korean fillers.
        if len(audio) < int(SAMPLE_RATE * 0.35):
            return ""
        result = session.transcribe(audio, context=context, language=args.language)
        ambient_language = result.language
        text = naturalize_live_text(result.text)
        if not text:
            return ""
        utterance_texts.append(text)
        captions.append(
            Caption(
                index=len(captions) + 1,
                emitted_at_sec=round(time.monotonic() - started_clock, 3),
                text=text,
            )
        )
        if args.plain:
            print(f"FINAL: {text}", flush=True)
        return text

    live = None
    if not args.plain:
        from rich.live import Live
        from rich.panel import Panel

        live = Live(
            Panel("모델 준비 완료. 말씀해 주세요…", title="Qwen3-ASR 1.7B"), refresh_per_second=8
        )
        live.start()

    def handle_block(block: np.ndarray) -> str:
        nonlocal processed_samples, asr_processed_samples, state, utterance_samples
        processed_samples += len(block)
        recorded_blocks.append(block)
        was_active = vad.active
        for speech_block in vad.push(block):
            asr_processed_samples += len(speech_block)
            asr_blocks.append(speech_block)
            if utterance_mode:
                utterance_blocks.append(speech_block)
                utterance_samples += len(speech_block)
            else:
                state = session.feed_audio(speech_block, state)
        if utterance_mode:
            silence_boundary = was_active and not vad.active
            reached_limit = utterance_samples >= SAMPLE_RATE * max_utterance_sec
            if silence_boundary or reached_limit:
                transcribe_ambient_utterance()
            return "듣는 중…" if vad.active else ""
        return process_stable(silence_boundary=was_active and not vad.active)

    def capture_loop() -> None:
        while True:
            elapsed = time.monotonic() - started_clock
            if args.duration is not None and elapsed >= args.duration:
                break
            if capture_errors:
                raise RuntimeError(capture_errors[-1])
            if capture_process is not None and capture_process.poll() is not None:
                raise RuntimeError("system audio capture helper stopped unexpectedly")
            try:
                block = audio_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            partial = handle_block(block)
            if live is not None:
                from rich.panel import Panel

                lag = max(0.0, elapsed - processed_samples / SAMPLE_RATE)
                listening = "발화 감지" if vad.active else "대기"
                status = (
                    f"{elapsed:.1f}s · {args.source} · {listening} · "
                    f"처리 지연 {lag:.1f}s · 오디오 경고 {overflow_count}"
                )
                live.update(Panel(_render_text(captions, partial, status), title="Qwen3-ASR 1.7B"))

    try:
        if args.source == "mic":
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=blocksize,
                device=device,
                callback=audio_callback,
            ):
                capture_loop()
        else:
            capture_loop()
    except KeyboardInterrupt:
        pass
    finally:
        if capture_process is not None:
            capture_process.terminate()
            try:
                capture_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                capture_process.kill()
            if capture_thread is not None:
                capture_thread.join(timeout=1)
        if live is not None:
            live.stop()

    capture_ended_clock = time.monotonic()
    # The capture callback continues while Metal inference is busy. Drain every
    # queued block after closing the input stream so the final second is not lost.
    while True:
        try:
            block = audio_queue.get_nowait()
        except queue.Empty:
            break
        handle_block(block)

    for speech_block in vad.flush():
        asr_processed_samples += len(speech_block)
        asr_blocks.append(speech_block)
        if utterance_mode:
            utterance_blocks.append(speech_block)
            utterance_samples += len(speech_block)
        else:
            state = session.feed_audio(speech_block, state)

    if utterance_mode:
        transcribe_ambient_utterance()
    else:
        state = _finish_accuracy(session, state, context, args.language)
        process_stable(final=True)
    recorded_audio = (
        np.concatenate(recorded_blocks) if recorded_blocks else np.array([], dtype=np.float32)
    )
    asr_audio = np.concatenate(asr_blocks) if asr_blocks else np.array([], dtype=np.float32)

    final_text = (
        naturalize_text(" ".join(utterance_texts))
        if utterance_mode
        else naturalize_live_text(state.text)
    )
    speaker_turns: list[dict[str, Any]] = []
    refine_audio = recorded_audio if args.diarize or max_quality_mode else asr_audio
    should_global_refine = args.diarize or (
        args.save_audio  # 저장 체크 해제 시 최종 정리를 건너뛰어 대기 시간 단축
        and not args.no_final_refine
        and args.quality_mode != "fast"
        and (not utterance_mode or max_quality_mode)
    )
    if refine_audio.size and should_global_refine:
        print("전체 문맥으로 최종 회의록을 정리하는 중…", file=sys.stderr)
        try:
            refined = session.transcribe(
                refine_audio,
                context=context,
                language=args.language,
                return_timestamps=args.diarize,
                diarize=args.diarize,
                diarization_num_speakers=args.num_speakers,
                diarization_min_speakers=args.min_speakers,
                diarization_max_speakers=args.max_speakers,
            )
        except (ImportError, RuntimeError) as exc:
            if args.diarize:
                raise RuntimeError(
                    "화자 분리 준비가 필요합니다. `uv sync --extra speakers`를 실행하고 "
                    "Hugging Face에서 pyannote 모델 약관에 동의한 뒤 HF_TOKEN을 설정하세요. "
                    f"원인: {exc}"
                ) from exc
            raise
        final_text = naturalize_text(refined.text)
        if args.diarize:
            speaker_turns = merge_speaker_segments(refined.speaker_segments or [])
            if speaker_turns:
                final_text = naturalize_text(" ".join(turn["text"] for turn in speaker_turns))
    elif not asr_audio.size:
        final_text = ""

    finished_clock = time.monotonic()
    capture_duration = capture_ended_clock - started_clock
    total_elapsed = finished_clock - started_clock
    metadata = {
        "model": args.model,
        "language": args.language,
        "source": args.source,
        "mixed_mode": args.mixed_mode if args.source == "mixed" else None,
        "speech_profile": args.speech_profile,
        "quality_mode": args.quality_mode,
        "started_at": started_at.isoformat(),
        "capture_duration_sec": round(capture_duration, 3),
        "total_elapsed_sec": round(total_elapsed, 3),
        "finalization_sec": round(finished_clock - capture_ended_clock, 3),
        "audio_processed_sec": round(processed_samples / SAMPLE_RATE, 3),
        "speech_processed_sec": round(asr_processed_samples / SAMPLE_RATE, 3),
        "audio_warning_count": overflow_count,
        "vad_threshold": args.vad_threshold,
        "vad_last_probability": round(vad.last_probability, 6),
        "vad_dropped_frames": vad.dropped_frames,
        "chunk_sec": args.chunk_sec,
        "max_context_sec": args.max_context_sec,
        "finalization_mode": "accuracy",
        "endpointing_mode": "energy",
        "context": context,
        "detected_language": ambient_language if utterance_mode else state.language,
        "recognition_mode": "utterance" if utterance_mode else "streaming",
        "final_refine": should_global_refine,
        "diarized": args.diarize,
        "speaker_count": len({turn["speaker"] for turn in speaker_turns}),
        "speaker_bounds": [args.min_speakers, args.max_speakers],
    }
    
    if args.save_audio:
        text_path, json_path = _save_results(
            args.output_dir, started_at, captions, final_text, metadata
        )
        stem = text_path.stem
        if speaker_turns:
            speakers_path = args.output_dir / f"{stem}.speakers.txt"
            speakers_path.write_text(speaker_transcript(speaker_turns) + "\n", encoding="utf-8")
            data = json.loads(json_path.read_text(encoding="utf-8"))
            data["speaker_turns"] = speaker_turns
            json_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"화자별 회의록: {speakers_path}")
        audio_path = args.output_dir / f"{stem}.wav"
        _write_wav(audio_path, recorded_audio)
        print(f"녹음 파일: {audio_path}")
        print(f"\n완료: {text_path}")
        print(f"구조화 결과: {json_path}")
    else:
        print("\n자막 작업이 종료되었습니다 (원본 WAV 저장 미선택으로 저장을 생략합니다).")
    return 0


def main(argv: Sequence[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        raise SystemExit(run(args))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(2, f"오류: {exc}\n")


if __name__ == "__main__":
    main()
