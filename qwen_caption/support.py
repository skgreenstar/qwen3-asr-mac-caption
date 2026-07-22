"""Beta support utilities: diagnostics, logs, and macOS Keychain access."""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from typing import Any

from . import __version__


APP_SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "Qwen Caption"
LOG_DIR = Path.home() / "Library" / "Logs" / "Qwen Caption"
TRANSCRIPT_DIR = Path.home() / "Documents" / "Qwen Caption" / "transcripts"
LOG_PATH = LOG_DIR / "qwen-caption.log"
KEYCHAIN_SERVICE = "Qwen Caption"
KEYCHAIN_ACCOUNT = "huggingface-token"


def get_hf_token() -> str | None:
    """Return a token from the environment or macOS Keychain without logging it."""
    for name in ("PYANNOTE_AUTH_TOKEN", "HUGGINGFACE_TOKEN", "HF_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    if sys.platform != "darwin":
        return None
    result = subprocess.run(
        [
            "/usr/bin/security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else None


def save_hf_token(token: str) -> None:
    """Store a Hugging Face token in the user's login Keychain."""
    token = token.strip()
    if not token:
        raise ValueError("토큰이 비어 있습니다.")
    if sys.platform != "darwin":
        raise OSError("키체인 저장은 macOS에서만 지원합니다.")
    result = subprocess.run(
        [
            "/usr/bin/security",
            "add-generic-password",
            "-U",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
            token,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or "macOS 키체인에 토큰을 저장하지 못했습니다.")


def append_log(message: str, *, category: str = "app") -> None:
    """Append one timestamped, secret-free line to the beta support log."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        clean = message.replace("\n", " ").strip()
        with LOG_PATH.open("a", encoding="utf-8") as stream:
            stream.write(f"{timestamp} [{category}] {clean}\n")
    except OSError:
        pass


def _model_cache_present(home: Path) -> bool:
    cache = home / ".cache" / "huggingface" / "hub"
    patterns = ("models--Qwen--Qwen3-ASR-1.7B", "models--mlx-community--Qwen3-ASR-1.7B*")
    return any(any(cache.glob(pattern)) for pattern in patterns)


def _native_helper_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "native" / (
            "qwen-system-audio-capture"
        )
    return Path(__file__).resolve().parents[2] / ".build" / "qwen-system-audio-capture"


def collect_diagnostics(home: Path | None = None) -> dict[str, Any]:
    """Collect a privacy-safe internal-beta environment report."""
    home = home or Path.home()
    try:
        free_gb = round(shutil.disk_usage(home).free / 1024**3, 1)
    except OSError:
        free_gb = None
    try:
        import sounddevice as sd

        microphone_count = sum(
            1 for device in sd.query_devices() if int(device["max_input_channels"]) > 0
        )
    except Exception:
        microphone_count = None
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "app_version": __version__,
        "packaged": bool(getattr(sys, "frozen", False)),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "macos": platform.mac_ver()[0],
        "free_disk_gb": free_gb,
        "model_1_7b_cached": _model_cache_present(home),
        "system_audio_helper": _native_helper_path().exists(),
        "microphone_count": microphone_count,
        "hf_token_configured": bool(get_hf_token()),
        "transcript_directory": str(home / "Documents" / "Qwen Caption" / "transcripts"),
        "log_file": str(home / "Library" / "Logs" / "Qwen Caption" / "qwen-caption.log"),
    }


def write_diagnostic_report(report: dict[str, Any]) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"diagnostics-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def diagnostic_summary(report: dict[str, Any]) -> str:
    lines = [
        f"Qwen Caption {report['app_version']} · {report['machine']} · macOS {report['macos']}",
        f"여유 공간: {report['free_disk_gb']} GB",
        f"1.7B 모델 캐시: {'있음' if report['model_1_7b_cached'] else '없음 (첫 실행 시 다운로드)' }",
        f"마이크 입력: {report['microphone_count'] if report['microphone_count'] is not None else '확인 실패'}개",
        f"내부 소리 도우미: {'정상' if report['system_audio_helper'] else '누락'}",
        f"화자 분리 토큰: {'설정됨' if report['hf_token_configured'] else '없음'}",
    ]
    warnings: list[str] = []
    if report["machine"] != "arm64":
        warnings.append("Apple Silicon(arm64)이 아닙니다.")
    if report["free_disk_gb"] is not None and report["free_disk_gb"] < 8:
        warnings.append("최소 8GB의 여유 공간을 권장합니다.")
    if not report["system_audio_helper"]:
        warnings.append("Mac 내부 소리 입력을 사용할 수 없습니다.")
    if warnings:
        lines.extend(["", "주의:", *[f"- {item}" for item in warnings]])
    else:
        lines.extend(["", "기본 환경 점검을 통과했습니다."])
    return "\n".join(lines)
