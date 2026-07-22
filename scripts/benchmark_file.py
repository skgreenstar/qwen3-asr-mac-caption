"""Measure warm local file transcription latency and real-time factor."""

from __future__ import annotations

import argparse
import json
import time

from mlx_qwen3_asr import Session, load_audio


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("audio")
    parser.add_argument("--model", default="Qwen/Qwen3-ASR-1.7B")
    parser.add_argument("--language", default="Korean")
    parser.add_argument("--context", default="")
    args = parser.parse_args()

    load_started = time.perf_counter()
    session = Session(model=args.model)
    load_sec = time.perf_counter() - load_started

    audio = load_audio(args.audio)
    audio_sec = len(audio) / 16_000
    infer_started = time.perf_counter()
    result = session.transcribe(audio, language=args.language, context=args.context)
    inference_sec = time.perf_counter() - infer_started

    print(
        json.dumps(
            {
                "model": args.model,
                "audio_sec": round(audio_sec, 3),
                "model_load_sec": round(load_sec, 3),
                "inference_sec": round(inference_sec, 3),
                "rtf": round(inference_sec / audio_sec, 4),
                "language": result.language,
                "text": result.text,
                "truncated": result.truncated,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
