from qwen_caption.gui import (
    ControlPanel,
    GuiSettings,
    build_caption_command,
    load_settings,
    save_settings,
)


def test_build_caption_command_for_ambient_microphone():
    settings = GuiSettings(
        source="mic",
        device="3: MacBook Microphone",
        speech_profile="ambient",
        context="데이터브릭스 디플로이",
        save_audio=True,
        diarize=True,
        max_speakers=30,
    )
    command = build_caption_command(settings, python="python")
    assert command == [
        "python",
        "-m",
        "qwen_caption.cli",
        "--plain",
        "--source",
        "mic",
        "--speech-profile",
        "ambient",
        "--quality-mode",
        "balanced",
        "--device",
        "3",
        "--context",
        "데이터브릭스 디플로이",
        "--save-audio",
        "--diarize",
        "--max-speakers",
        "30",
    ]


def test_gui_settings_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    expected = GuiSettings(theme="transparent_black", font_size=56, max_lines=2)
    save_settings(expected, path)
    assert load_settings(path) == expected


def test_build_caption_command_combines_multiple_dictionary_files():
    settings = GuiSettings(
        context="직접 입력",
        context_files=["/tmp/medical.txt", "/tmp/technical.txt"],
        save_audio=False,
    )
    command = build_caption_command(settings, python="python")
    assert command[-6:] == [
        "--context",
        "직접 입력",
        "--context-file",
        "/tmp/medical.txt",
        "--context-file",
        "/tmp/technical.txt",
    ]


def test_quality_status_explains_when_selection_applies():
    assert ControlPanel._quality_status_text("balanced") == (
        "현재 선택: 균형 · 다음 자막 시작부터 적용"
    )


def test_caption_overlay_partial_rendering():
    import tkinter as tk
    from qwen_caption.gui import CaptionOverlay, GuiSettings

    root = tk.Tk()
    overlay = CaptionOverlay(root, GuiSettings(font_size=12))
    try:
        overlay.append_caption("완성된 문장입니다.")
        overlay.set_partial("입력 중인 단")
        
        # Verify both final and partial lines exist in visual lines
        visual = overlay._visual_lines()
        assert any("완성된" in line for line in visual)
        assert any("입력" in line for line in visual)
        
        # Append another caption, verify partial is cleared
        overlay.append_caption("다음 문장입니다.")
        assert overlay.partial_text == ""
        visual2 = overlay._visual_lines()
        assert not any("입력" in line for line in visual2)
    finally:
        root.destroy()
