# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules


ROOT = Path(SPEC).resolve().parents[1]
datas = []
binaries = [(str(ROOT / ".build" / "qwen-system-audio-capture"), "native")]
hiddenimports = []

for package in ("mlx", "mlx_qwen3_asr", "silero_vad"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# These backends are loaded only when the user enables speaker diarization.
# collect_all is required here: pyannote reads config.yaml at import time and
# TorchCodec loads versioned dylibs that hidden-import discovery cannot bundle.
for package in ("pyannote.audio", "torchcodec", "torchaudio"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# Namespace siblings used by pyannote.audio still need their Python modules.
for package in ("pyannote.core", "pyannote.database", "pyannote.metrics", "pyannote.pipeline"):
    hiddenimports += collect_submodules(package)

analysis = Analysis(
    [str(ROOT / "packaging" / "qwen_caption_app.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Qwen Caption",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    target_arch="arm64",
)

collection = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="Qwen Caption",
)

app = BUNDLE(
    collection,
    name="Qwen Caption.app",
    bundle_identifier="com.skgreenstar.qwencaption",
    info_plist={
        "CFBundleDisplayName": "Qwen Caption",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "15.0",
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "실시간 자막을 만들기 위해 마이크 음성을 사용합니다.",
        "NSAudioCaptureUsageDescription": "회의와 영상의 실시간 자막을 만들기 위해 Mac 내부 소리를 사용합니다.",
        "NSScreenCaptureUsageDescription": "Mac 내부 소리를 캡처해 실시간 자막을 만들기 위해 사용합니다.",
    },
)
