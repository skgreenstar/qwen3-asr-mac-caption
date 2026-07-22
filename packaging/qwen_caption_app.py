"""PyInstaller entry point for the macOS application bundle."""

from __future__ import annotations

import sys


def beta_self_test() -> int:
    """Exercise imports that are otherwise reached only after GUI interaction."""
    import json

    from qwen_caption.support import collect_diagnostics

    report = collect_diagnostics()
    imports = {}
    required_modules = ("mlx", "mlx_qwen3_asr", "silero_vad", "sounddevice", "torch")
    optional_modules = ("pyannote.audio", "torchcodec")
    for module in (*required_modules, *optional_modules):
        try:
            __import__(module)
            imports[module] = "ok"
        except Exception as exc:
            imports[module] = f"error: {type(exc).__name__}: {exc}"
    report["imports"] = imports
    report["required_imports_ok"] = all(imports[module] == "ok" for module in required_modules)
    report["diarization_imports_ok"] = all(
        imports[module] == "ok" for module in optional_modules
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["required_imports_ok"] else 1


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--beta-self-test":
        raise SystemExit(beta_self_test())
    if len(sys.argv) > 1 and sys.argv[1] == "--asr-worker":
        from qwen_caption.cli import main as cli_main

        cli_main(sys.argv[2:])
        return

    from qwen_caption.gui import main as gui_main

    gui_main()


if __name__ == "__main__":
    main()
