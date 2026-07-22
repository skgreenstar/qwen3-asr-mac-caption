from pathlib import Path
from unittest.mock import Mock, patch

from qwen_caption.support import collect_diagnostics, diagnostic_summary, get_hf_token


def test_get_hf_token_prefers_environment(monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "secret-test-token")
    assert get_hf_token() == "secret-test-token"


def test_get_hf_token_missing_from_keychain(monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGINGFACE_TOKEN", raising=False)
    monkeypatch.delenv("PYANNOTE_AUTH_TOKEN", raising=False)
    with patch("qwen_caption.support.subprocess.run", return_value=Mock(returncode=44, stdout="")):
        assert get_hf_token() is None


def test_collect_diagnostics_is_privacy_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "must-not-leak")
    with patch("qwen_caption.support.shutil.disk_usage") as disk_usage:
        disk_usage.return_value = Mock(free=20 * 1024**3)
        report = collect_diagnostics(tmp_path)
    assert report["hf_token_configured"] is True
    assert "must-not-leak" not in repr(report)
    assert report["free_disk_gb"] == 20.0
    assert report["transcript_directory"] == str(
        Path(tmp_path) / "Documents" / "Qwen Caption" / "transcripts"
    )


def test_diagnostic_summary_warns_for_low_disk():
    report = {
        "app_version": "0.1.0",
        "machine": "arm64",
        "macos": "15.5",
        "free_disk_gb": 4.0,
        "model_1_7b_cached": False,
        "microphone_count": 1,
        "system_audio_helper": True,
        "hf_token_configured": False,
    }
    summary = diagnostic_summary(report)
    assert "최소 8GB" in summary
    assert "토큰: 없음" in summary
