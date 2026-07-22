"""Native macOS control panel and always-on-top caption overlay."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable

from .formatting import wrap_caption_lines
from .support import (
    LOG_DIR,
    LOG_PATH,
    append_log,
    collect_diagnostics,
    diagnostic_summary,
    get_hf_token,
    save_hf_token,
    write_diagnostic_report,
)


APP_NAME = "Qwen Caption"
SETTINGS_PATH = (
    Path.home() / "Library" / "Application Support" / "Qwen Caption" / "settings.json"
)


@dataclass
class GuiSettings:
    source: str = "mic"
    mixed_mode: str = "auto"
    device: str = ""
    speech_profile: str = "ambient"
    quality_mode: str = "balanced"
    context: str = ""
    context_files: list[str] = field(default_factory=list)
    diarize: bool = False
    max_speakers: int = 20
    save_audio: bool = True
    theme: str = "black_yellow"
    font_size: int = 42
    max_lines: int = 3
    overlay_width_percent: int = 82
    overlay_height: int = 190
    always_on_top: bool = True
    overlay_visible: bool = True


def load_settings(path: Path = SETTINGS_PATH) -> GuiSettings:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw.get("context_files", []), list):
            raw["context_files"] = []
        allowed = GuiSettings.__dataclass_fields__.keys()
        return GuiSettings(**{key: value for key, value in raw.items() if key in allowed})
    except (OSError, ValueError, TypeError):
        return GuiSettings()


def save_settings(settings: GuiSettings, path: Path = SETTINGS_PATH) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        # Captioning must remain usable even if preferences cannot be persisted.
        pass


def build_caption_command(settings: GuiSettings, python: str = sys.executable) -> list[str]:
    command = [python]
    if getattr(sys, "frozen", False):
        command.append("--asr-worker")
    else:
        command.extend(["-m", "qwen_caption.cli"])
    command.extend(
        [
        "--plain",
        "--source",
        settings.source,
        "--speech-profile",
        settings.speech_profile,
        "--quality-mode",
        settings.quality_mode,
        ]
    )
    if settings.source == "mic" and settings.device:
        command.extend(["--device", settings.device.split(":", 1)[0]])
    if settings.source == "mixed":
        command.extend(["--mixed-mode", settings.mixed_mode])
    if settings.context.strip():
        command.extend(["--context", settings.context.strip()])
    for context_file in settings.context_files:
        command.extend(["--context-file", context_file])
    if settings.save_audio:
        command.append("--save-audio")
    if settings.diarize:
        command.extend(["--diarize", "--max-speakers", str(settings.max_speakers)])
    return command


class CaptionOverlay(tk.Toplevel):
    def __init__(self, master: tk.Misc, settings: GuiSettings) -> None:
        super().__init__(master)
        self.settings = settings
        self.history: deque[str] = deque(maxlen=200)
        self.partial_text = ""
        self.history_offset = 0
        self._drag_x = 0
        self._drag_y = 0
        self._resize_start_x = 0
        self._resize_start_y = 0
        self._resize_start_width = 0
        self._resize_start_height = 0
        self.on_size_change: Callable[[int, int], None] | None = None
        self.overrideredirect(True)
        self.geometry(self._default_geometry())
        self.label = tk.Label(
            self,
            text="자막 미리보기",
            justify="center",
            anchor="center",
            padx=26,
            pady=14,
            wraplength=max(600, self.winfo_screenwidth() - 180),
        )
        self.label.pack(fill="both", expand=True)
        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=self._scrollbar_command,
        )
        self.scrollbar.place(relx=1.0, rely=0.0, relheight=0.86, anchor="ne")
        self.resize_grip = tk.Label(
            self,
            text="◢",
            font=("Arial", 16, "bold"),
            padx=4,
            pady=1,
            cursor="bottom_right_corner",
        )
        self.resize_grip.place(relx=1.0, rely=1.0, anchor="se")
        for widget in (self, self.label):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._drag)
            widget.bind("<MouseWheel>", self._scroll_history)
        self.resize_grip.bind("<ButtonPress-1>", self._start_resize)
        self.resize_grip.bind("<B1-Motion>", self._resize)
        self.apply_settings(settings)

    def _default_geometry(self) -> str:
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        width = max(500, int(screen_width * self.settings.overlay_width_percent / 100))
        height = self.settings.overlay_height
        x = (screen_width - width) // 2
        y = max(20, screen_height - height - 90)
        return f"{width}x{height}+{x}+{y}"

    def _start_drag(self, event: tk.Event[Any]) -> None:
        self._drag_x = event.x_root - self.winfo_x()
        self._drag_y = event.y_root - self.winfo_y()

    def _drag(self, event: tk.Event[Any]) -> None:
        self.geometry(f"+{event.x_root - self._drag_x}+{event.y_root - self._drag_y}")

    def _scroll_history(self, event: tk.Event[Any]) -> None:
        visible_count = max(1, self.settings.max_lines)
        max_offset = max(0, len(self._visual_lines()) - visible_count)
        if event.delta > 0:
            self.history_offset = min(max_offset, self.history_offset + 1)
        elif event.delta < 0:
            self.history_offset = max(0, self.history_offset - 1)
        self._render()

    def _scrollbar_command(self, action: str, value: str, units: str | None = None) -> None:
        visible_count = max(1, self.settings.max_lines)
        max_offset = max(0, len(self._visual_lines()) - visible_count)
        if action == "moveto":
            oldest_start = round(float(value) * max_offset)
            self.history_offset = max_offset - oldest_start
        elif action == "scroll":
            amount = int(value)
            step = visible_count if units == "pages" else 1
            self.history_offset = max(0, min(max_offset, self.history_offset - amount * step))
        self._render()

    def _start_resize(self, event: tk.Event[Any]) -> None:
        self._resize_start_x = event.x_root
        self._resize_start_y = event.y_root
        self._resize_start_width = self.winfo_width()
        self._resize_start_height = self.winfo_height()

    def _resize(self, event: tk.Event[Any]) -> None:
        width = max(500, self._resize_start_width + event.x_root - self._resize_start_x)
        height = max(90, self._resize_start_height + event.y_root - self._resize_start_y)
        self.geometry(f"{width}x{height}")
        self.label.configure(wraplength=max(420, width - 70))
        if self.on_size_change is not None:
            self.on_size_change(width, height)

    def reset_position(self) -> None:
        self.geometry(self._default_geometry())

    def move_to(self, position: str) -> None:
        self.update_idletasks()
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        width = self.winfo_width()
        height = self.winfo_height()
        x = (screen_width - width) // 2
        if position == "top":
            y = 55
        elif position == "center":
            y = (screen_height - height) // 2
        else:
            y = max(20, screen_height - height - 90)
        self.geometry(f"+{x}+{y}")

    def set_size(self, width_percent: int, height: int) -> None:
        self.update_idletasks()
        width = max(500, int(self.winfo_screenwidth() * width_percent / 100))
        height = max(90, height)
        x = self.winfo_x()
        y = self.winfo_y()
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.label.configure(wraplength=max(420, width - 70))

    def apply_settings(self, settings: GuiSettings) -> None:
        self.settings = settings
        self.attributes("-topmost", settings.always_on_top)
        self.label.configure(font=("Apple SD Gothic Neo", settings.font_size, "bold"))
        self.set_size(settings.overlay_width_percent, settings.overlay_height)
        if settings.theme == "transparent_black":
            try:
                self.attributes("-transparent", True)
                background = "systemTransparent"
            except tk.TclError:
                background = "#f4f4f4"
                self.attributes("-alpha", 0.90)
            self.configure(bg=background)
            self.label.configure(bg=background, fg="#050505")
            self.resize_grip.configure(bg=background, fg="#333333")
        else:
            try:
                self.attributes("-transparent", False)
            except tk.TclError:
                pass
            self.attributes("-alpha", 0.94)
            self.configure(bg="#101010")
            self.label.configure(bg="#101010", fg="#ffd83d")
            self.resize_grip.configure(bg="#101010", fg="#aaaaaa")
        if settings.overlay_visible:
            self.deiconify()
        else:
            self.withdraw()
        self._render()

    def clear(self, placeholder: str = "음성을 기다리는 중…") -> None:
        self.history.clear()
        self.partial_text = ""
        self.history_offset = 0
        self.label.configure(text=placeholder)

    def set_placeholder(self, text: str) -> None:
        if not self.history and not self.partial_text:
            self.label.configure(text=text)

    def set_partial(self, text: str) -> None:
        self.partial_text = text.strip()
        self._render()

    def append_caption(self, text: str) -> None:
        text = text.strip()
        if text:
            self.partial_text = ""
            self.history.append(text)
            self.history_offset = 0
            self._render()

    def _render(self) -> None:
        if not self.history and not self.partial_text:
            return
        history = self._visual_lines()
        max_offset = max(0, len(history) - max(1, self.settings.max_lines))
        self.history_offset = min(self.history_offset, max_offset)
        end = len(history) - self.history_offset
        start = max(0, end - max(1, self.settings.max_lines))
        visible = history[start:end]
        self.label.configure(text="\n".join(visible))
        self.scrollbar.set(start / len(history), end / len(history))

    def _visual_lines(self) -> list[str]:
        available_width = max(420, self.winfo_width() - 90)
        # Apple SD Gothic Neo Korean glyphs are close to one em wide, while
        # ASCII glyphs are roughly half an em. East-Asian column counting in
        # wrap_caption_lines accounts for that difference.
        max_columns = max(16, int(available_width / (self.settings.font_size * 0.52)))
        lines: list[str] = []
        for caption in self.history:
            lines.extend(wrap_caption_lines(caption, max_columns))
        if self.partial_text:
            lines.extend(wrap_caption_lines(self.partial_text, max_columns))
        return lines


class ControlPanel(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Qwen Caption 설정")
        self.geometry("560x720")
        self.minsize(520, 680)
        self.settings = load_settings()
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        self.recent_status: deque[str] = deque(maxlen=12)
        self._closing = False
        self._build_variables()
        self.overlay = CaptionOverlay(self, self.settings)
        self.overlay.on_size_change = self._overlay_resized
        self._build_ui()
        self.attributes("-topmost", True)
        self.bind("<FocusIn>", lambda _event: self.lift())
        self._refresh_source_controls()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(40, self._poll_events)

    def _build_variables(self) -> None:
        s = self.settings
        self.source_var = tk.StringVar(value=s.source)
        self.mixed_mode_var = tk.StringVar(value=s.mixed_mode)
        self.device_var = tk.StringVar(value=s.device)
        self.profile_var = tk.StringVar(value=s.speech_profile)
        self.quality_var = tk.StringVar(value=s.quality_mode)
        self.quality_status_var = tk.StringVar(value=self._quality_status_text(s.quality_mode))
        self.context_var = tk.StringVar(value=s.context)
        self.context_files = list(s.context_files)
        self.diarize_var = tk.BooleanVar(value=s.diarize)
        self.max_speakers_var = tk.IntVar(value=s.max_speakers)
        self.save_audio_var = tk.BooleanVar(value=s.save_audio)
        self.theme_var = tk.StringVar(value=s.theme)
        self.font_size_var = tk.IntVar(value=s.font_size)
        self.max_lines_var = tk.IntVar(value=s.max_lines)
        self.overlay_width_var = tk.IntVar(value=s.overlay_width_percent)
        self.overlay_height_var = tk.IntVar(value=s.overlay_height)
        self.topmost_var = tk.BooleanVar(value=s.always_on_top)
        self.overlay_visible_var = tk.BooleanVar(value=s.overlay_visible)
        self.status_var = tk.StringVar(value="준비됨")
        self.token_status_var = tk.StringVar()
        self._refresh_token_status()

    def _build_ui(self) -> None:
        container = ttk.Frame(self, padding=14)
        container.pack(fill="both", expand=True)

        # Reserve the action area before the expanding notebook. Tk allocates
        # packed widgets in creation order, so a large tab must never be able
        # to push the primary start/stop control below the visible window.
        footer = ttk.Frame(container)
        footer.pack(side="bottom", fill="x")
        support_row = ttk.Frame(footer)
        support_row.pack(fill="x", pady=(10, 0))
        ttk.Button(support_row, text="환경 점검", command=self._show_diagnostics).pack(side="left")
        ttk.Button(support_row, text="로그 폴더 열기", command=self._open_log_folder).pack(
            side="left", padx=8
        )
        ttk.Button(support_row, text="회의록 폴더 열기", command=self._open_transcripts_folder).pack(
            side="left"
        )

        ttk.Separator(footer).pack(fill="x", pady=(14, 10))
        status_row = ttk.Frame(footer)
        status_row.pack(fill="x")
        ttk.Label(status_row, textvariable=self.status_var).pack(
            side="left", fill="x", expand=True
        )
        self.action_button = tk.Label(
            status_row,
            font=("Apple SD Gothic Neo", 15, "bold"),
            padx=24,
            pady=11,
            relief="flat",
            borderwidth=0,
        )
        self.action_button.pack(side="right", padx=(12, 0))
        self._set_action_state("ready")

        notebook = ttk.Notebook(container)
        notebook.pack(side="top", fill="both", expand=True)

        input_tab = ttk.Frame(notebook, padding=16)
        recognition_tab = ttk.Frame(notebook, padding=16)
        display_tab = ttk.Frame(notebook, padding=16)
        dictionary_tab = ttk.Frame(notebook, padding=16)
        notebook.add(input_tab, text="입력")
        notebook.add(recognition_tab, text="인식")
        notebook.add(dictionary_tab, text="사전")
        notebook.add(display_tab, text="화면")
        self._build_input_tab(input_tab)
        self._build_recognition_tab(recognition_tab)
        self._build_dictionary_tab(dictionary_tab)
        self._build_display_tab(display_tab)

    def _set_action_state(self, state: str) -> None:
        self.action_button.unbind("<Button-1>")
        if state == "ready":
            self.action_button.configure(
                text="▶  자막 시작",
                bg="#147d3f",
                fg="white",
                cursor="pointinghand",
            )
            self.action_button.bind("<Button-1>", lambda _event: self.start())
        elif state == "running":
            self.action_button.configure(
                text="■  자막 중지",
                bg="#b42318",
                fg="white",
                cursor="pointinghand",
            )
            self.action_button.bind("<Button-1>", lambda _event: self.stop())
        elif state == "finalizing":
            self.action_button.configure(
                text="⚡  강제 종료",
                bg="#f2c94c",
                fg="black",
                cursor="pointinghand",
            )
            self.action_button.bind("<Button-1>", lambda _event: self.force_stop())
        else:
            self.action_button.configure(
                text="…",
                bg="#555555",
                fg="#eeeeee",
                cursor="arrow",
            )

    def _build_input_tab(self, tab: ttk.Frame) -> None:
        ttk.Label(tab, text="소리 입력", font=("Apple SD Gothic Neo", 14, "bold")).pack(anchor="w")
        for text, value in (
            ("마이크", "mic"),
            ("Mac 내부 소리 (Zoom · Meet · YouTube)", "system"),
            ("내부 소리 + 마이크", "mixed"),
        ):
            ttk.Radiobutton(
                tab,
                text=text,
                value=value,
                variable=self.source_var,
                command=self._refresh_source_controls,
            ).pack(anchor="w", pady=4)

        ttk.Label(tab, text="마이크 장치").pack(anchor="w", pady=(16, 4))
        self.device_box = ttk.Combobox(
            tab,
            textvariable=self.device_var,
            values=self._microphone_devices(),
            state="readonly",
        )
        self.device_box.pack(fill="x")
        if not self.device_var.get():
            self.device_box.set("기본 장치")

        ttk.Label(tab, text="혼합 방식").pack(anchor="w", pady=(16, 4))
        self.mixed_box = ttk.Combobox(
            tab,
            textvariable=self.mixed_mode_var,
            values=("auto", "sum"),
            state="readonly",
        )
        self.mixed_box.pack(fill="x")
        ttk.Label(
            tab,
            text="auto: 시스템 소리를 우선해 스피커 중복을 방지 · sum: 이어폰 사용 시 양쪽 보존",
            wraplength=470,
            foreground="#666666",
        ).pack(anchor="w", pady=(5, 0))

    def _build_recognition_tab(self, tab: ttk.Frame) -> None:
        ttk.Label(tab, text="대화 환경", font=("Apple SD Gothic Neo", 14, "bold")).pack(anchor="w")
        ttk.Radiobutton(
            tab,
            text="가까운 주 발화자 중심",
            value="primary",
            variable=self.profile_var,
        ).pack(anchor="w", pady=5)
        ttk.Radiobutton(
            tab,
            text="작고 먼 주변 대화까지 수집",
            value="ambient",
            variable=self.profile_var,
        ).pack(anchor="w", pady=5)

        ttk.Label(tab, text="품질 / 속도", font=("Apple SD Gothic Neo", 14, "bold")).pack(
            anchor="w", pady=(14, 2)
        )
        for text, value in (
            ("빠른 자막 · 약 1~2초 지연", "fast"),
            ("균형 · 약 2~4초 지연 (권장)", "balanced"),
            ("최고 품질 · 약 3~7초 지연 + 종료 후 정밀 전사", "max"),
        ):
            ttk.Radiobutton(
                tab,
                text=text,
                value=value,
                variable=self.quality_var,
                command=self._quality_changed,
            ).pack(anchor="w", pady=3)
        ttk.Label(
            tab,
            textvariable=self.quality_status_var,
            foreground="#2f80ed",
        ).pack(anchor="w", pady=(5, 0))

        ttk.Label(tab, text="빠른 문맥 힌트").pack(anchor="w", pady=(12, 4))
        ttk.Entry(tab, textvariable=self.context_var).pack(fill="x")
        ttk.Label(
            tab,
            text="예: 데이터브릭스 디플로이 Kubernetes GraphRAG",
            foreground="#666666",
        ).pack(anchor="w", pady=(4, 10))

        ttk.Checkbutton(
            tab,
            text="종료 후 화자 자동 분리 (실험 기능)",
            variable=self.diarize_var,
        ).pack(anchor="w", pady=4)
        speaker_row = ttk.Frame(tab)
        speaker_row.pack(fill="x", pady=5)
        ttk.Label(speaker_row, text="탐색할 최대 화자 수").pack(side="left")
        ttk.Spinbox(
            speaker_row,
            from_=2,
            to=100,
            textvariable=self.max_speakers_var,
            width=7,
        ).pack(side="right")
        ttk.Label(
            tab,
            text="화자 분리는 중지 후 회의록에 적용되며 Hugging Face 모델 약관 동의가 필요합니다.",
            foreground="#666666",
            wraplength=470,
        ).pack(anchor="w", pady=(2, 5))
        token_row = ttk.Frame(tab)
        token_row.pack(fill="x", pady=(0, 10))
        ttk.Label(token_row, textvariable=self.token_status_var).pack(side="left")
        ttk.Button(token_row, text="HF 토큰 설정", command=self._set_hf_token).pack(side="right")
        ttk.Checkbutton(tab, text="원본 WAV 저장", variable=self.save_audio_var).pack(anchor="w")

    def _build_dictionary_tab(self, tab: ttk.Frame) -> None:
        ttk.Label(
            tab,
            text="단어 사전",
            font=("Apple SD Gothic Neo", 14, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            tab,
            text="UTF-8 TXT 사전을 여러 개 등록할 수 있습니다. 등록된 사전은 모두 이번 인식에 적용됩니다.",
            wraplength=470,
            foreground="#666666",
        ).pack(anchor="w", pady=(5, 12))

        list_frame = ttk.Frame(tab)
        list_frame.pack(fill="both", expand=True)
        self.dictionary_list = tk.Listbox(
            list_frame,
            selectmode="extended",
            activestyle="dotbox",
            font=("Apple SD Gothic Neo", 12),
        )
        dictionary_scroll = ttk.Scrollbar(
            list_frame,
            orient="vertical",
            command=self.dictionary_list.yview,
        )
        self.dictionary_list.configure(yscrollcommand=dictionary_scroll.set)
        self.dictionary_list.pack(side="left", fill="both", expand=True)
        dictionary_scroll.pack(side="right", fill="y")
        self._refresh_dictionary_list()

        button_row = ttk.Frame(tab)
        button_row.pack(fill="x", pady=(12, 8))
        ttk.Button(button_row, text="TXT 사전 추가", command=self._add_dictionaries).pack(
            side="left"
        )
        ttk.Button(button_row, text="선택 삭제", command=self._remove_dictionaries).pack(
            side="left", padx=8
        )
        ttk.Button(button_row, text="파일 열기", command=self._open_dictionary).pack(side="left")
        ttk.Label(
            tab,
            text="예시: 데이터브릭스\n레이크하우스\nGenie Space\nKubernetes",
            justify="left",
            foreground="#777777",
        ).pack(anchor="w", pady=(8, 0))

    def _refresh_dictionary_list(self) -> None:
        if not hasattr(self, "dictionary_list"):
            return
        self.dictionary_list.delete(0, "end")
        for path in self.context_files:
            file_path = Path(path)
            self.dictionary_list.insert("end", f"{file_path.name}  —  {file_path.parent}")

    def _add_dictionaries(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self,
            title="단어 사전 선택",
            filetypes=(("텍스트 사전", "*.txt"), ("모든 파일", "*.*")),
        )
        for path in paths:
            if path not in self.context_files:
                self.context_files.append(path)
        self._refresh_dictionary_list()
        save_settings(self._collect_settings())

    def _remove_dictionaries(self) -> None:
        selected = set(self.dictionary_list.curselection())
        self.context_files = [
            path for index, path in enumerate(self.context_files) if index not in selected
        ]
        self._refresh_dictionary_list()
        save_settings(self._collect_settings())

    def _open_dictionary(self) -> None:
        selected = self.dictionary_list.curselection()
        if not selected:
            return
        path = self.context_files[selected[0]]
        try:
            subprocess.Popen(["open", path])
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"사전 파일을 열지 못했습니다.\n{exc}")

    def _build_display_tab(self, tab: ttk.Frame) -> None:
        ttk.Label(tab, text="자막 모양", font=("Apple SD Gothic Neo", 14, "bold")).pack(anchor="w")
        ttk.Radiobutton(
            tab,
            text="검정 배경 + 노란 글씨",
            value="black_yellow",
            variable=self.theme_var,
            command=self._apply_display,
        ).pack(anchor="w", pady=5)
        ttk.Radiobutton(
            tab,
            text="투명 배경 + 검정 글씨",
            value="transparent_black",
            variable=self.theme_var,
            command=self._apply_display,
        ).pack(anchor="w", pady=5)

        ttk.Label(tab, text="글자 크기").pack(anchor="w", pady=(16, 0))
        tk.Scale(
            tab,
            from_=24,
            to=80,
            orient="horizontal",
            variable=self.font_size_var,
            command=lambda _value: self._apply_display(),
        ).pack(fill="x")

        ttk.Label(tab, text="자막 창 너비").pack(anchor="w", pady=(8, 0))
        tk.Scale(
            tab,
            from_=40,
            to=100,
            orient="horizontal",
            variable=self.overlay_width_var,
            command=lambda _value: self._apply_display(),
        ).pack(fill="x")

        ttk.Label(tab, text="자막 창 높이").pack(anchor="w", pady=(8, 0))
        tk.Scale(
            tab,
            from_=90,
            to=420,
            resolution=10,
            orient="horizontal",
            variable=self.overlay_height_var,
            command=lambda _value: self._apply_display(),
        ).pack(fill="x")

        lines_row = ttk.Frame(tab)
        lines_row.pack(fill="x", pady=10)
        ttk.Label(lines_row, text="화면에 표시할 줄 수").pack(side="left")
        ttk.Spinbox(
            lines_row,
            from_=1,
            to=6,
            textvariable=self.max_lines_var,
            width=7,
            command=self._apply_display,
        ).pack(side="right")
        ttk.Checkbutton(
            tab,
            text="항상 다른 창 위에 표시",
            variable=self.topmost_var,
            command=self._apply_display,
        ).pack(anchor="w", pady=5)
        ttk.Checkbutton(
            tab,
            text="자막 창 보이기",
            variable=self.overlay_visible_var,
            command=self._apply_display,
        ).pack(anchor="w", pady=5)
        position_row = ttk.Frame(tab)
        position_row.pack(fill="x", pady=(16, 0))
        ttk.Label(position_row, text="빠른 위치").pack(side="left", padx=(0, 10))
        for text, position in (("상단", "top"), ("가운데", "center"), ("하단", "bottom")):
            ttk.Button(
                position_row,
                text=text,
                command=lambda value=position: self.overlay.move_to(value),
            ).pack(side="left", padx=3)
        ttk.Button(position_row, text="초기화", command=self.overlay.reset_position).pack(
            side="right"
        )
        ttk.Label(
            tab,
            text="창을 끌어 이동하고 우하단 ◢로 크기를 바꿉니다. 휠이나 오른쪽 막대로 이전 자막을 볼 수 있습니다.",
            wraplength=470,
            foreground="#666666",
        ).pack(anchor="w", pady=(6, 0))

    def _microphone_devices(self) -> list[str]:
        values = ["기본 장치"]
        try:
            import sounddevice as sd

            for index, device in enumerate(sd.query_devices()):
                if int(device["max_input_channels"]) > 0:
                    values.append(f"{index}: {device['name']}")
        except Exception:
            pass
        return values

    def _refresh_token_status(self) -> None:
        configured = bool(get_hf_token())
        if hasattr(self, "token_status_var"):
            self.token_status_var.set(
                "화자 분리 토큰: 설정됨" if configured else "화자 분리 토큰: 없음"
            )

    @staticmethod
    def _quality_status_text(value: str) -> str:
        label = {
            "fast": "빠른 자막",
            "balanced": "균형",
            "max": "최고 품질",
        }.get(value, value)
        return f"현재 선택: {label} · 다음 자막 시작부터 적용"

    def _quality_changed(self) -> None:
        value = self.quality_var.get()
        self.quality_status_var.set(self._quality_status_text(value))
        self.settings = self._collect_settings()
        save_settings(self.settings)
        label = {"fast": "빠른 자막", "balanced": "균형", "max": "최고 품질"}.get(
            value, value
        )
        self.status_var.set(f"품질 설정 저장됨: {label}")

    def _set_hf_token(self) -> None:
        token = simpledialog.askstring(
            APP_NAME,
            "Hugging Face 읽기 토큰을 입력하세요.\n토큰은 macOS 키체인에만 저장됩니다.",
            parent=self,
            show="*",
        )
        if token is None:
            return
        try:
            save_hf_token(token)
        except (OSError, ValueError) as exc:
            messagebox.showerror(APP_NAME, f"토큰을 저장하지 못했습니다.\n{exc}")
            return
        self._refresh_token_status()
        messagebox.showinfo(APP_NAME, "토큰을 macOS 키체인에 저장했습니다.")

    def _show_diagnostics(self) -> None:
        try:
            report = collect_diagnostics()
            path = write_diagnostic_report(report)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"환경 점검 보고서를 저장하지 못했습니다.\n{exc}")
            return
        append_log(f"diagnostic report: {path}")
        messagebox.showinfo(APP_NAME, f"{diagnostic_summary(report)}\n\n보고서: {path}")

    def _open_log_folder(self) -> None:
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(["/usr/bin/open", str(LOG_DIR)])
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"로그 폴더를 열지 못했습니다.\n{exc}")

    def _open_transcripts_folder(self) -> None:
        try:
            working_dir = Path.home() / "Documents" / "Qwen Caption"
            working_dir.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(["/usr/bin/open", str(working_dir)])
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"회의록 폴더를 열지 못했습니다.\n{exc}")

    def _refresh_source_controls(self) -> None:
        source = self.source_var.get()
        self.device_box.configure(state="readonly" if source == "mic" else "disabled")
        self.mixed_box.configure(state="readonly" if source == "mixed" else "disabled")

    def _collect_settings(self) -> GuiSettings:
        device = self.device_var.get()
        if device == "기본 장치":
            device = ""
        return GuiSettings(
            source=self.source_var.get(),
            mixed_mode=self.mixed_mode_var.get(),
            device=device,
            speech_profile=self.profile_var.get(),
            quality_mode=self.quality_var.get(),
            context=self.context_var.get(),
            context_files=list(self.context_files),
            diarize=self.diarize_var.get(),
            max_speakers=max(2, self.max_speakers_var.get()),
            save_audio=self.save_audio_var.get(),
            theme=self.theme_var.get(),
            font_size=self.font_size_var.get(),
            max_lines=max(1, self.max_lines_var.get()),
            overlay_width_percent=self.overlay_width_var.get(),
            overlay_height=self.overlay_height_var.get(),
            always_on_top=self.topmost_var.get(),
            overlay_visible=self.overlay_visible_var.get(),
        )

    def _apply_display(self) -> None:
        self.settings = self._collect_settings()
        self.overlay.apply_settings(self.settings)
        save_settings(self.settings)

    def _overlay_resized(self, width: int, height: int) -> None:
        percent = round(width / self.overlay.winfo_screenwidth() * 100)
        self.overlay_width_var.set(max(40, min(100, percent)))
        self.overlay_height_var.set(max(90, min(420, height)))

    def start(self) -> None:
        if self.process is not None:
            return
        self.settings = self._collect_settings()
        token = get_hf_token() if self.settings.diarize else None
        if self.settings.diarize and not token:
            messagebox.showerror(
                APP_NAME,
                "화자 분리를 사용하려면 먼저 'HF 토큰 설정'을 눌러 토큰을 등록하세요.\n"
                "pyannote 모델 페이지에서 약관 동의도 필요합니다.",
            )
            return
        save_settings(self.settings)
        self.overlay.apply_settings(self.settings)
        self.overlay.clear("모델을 준비하는 중…")
        command = build_caption_command(self.settings)
        try:
            working_dir = Path.home() / "Documents" / "Qwen Caption"
            working_dir.mkdir(parents=True, exist_ok=True)
            environment = os.environ.copy()
            if token:
                environment["HF_TOKEN"] = token
            self.recent_status.clear()
            append_log(
                f"start source={self.settings.source} quality={self.settings.quality_mode} "
                f"profile={self.settings.speech_profile} diarize={self.settings.diarize}"
            )
            self.process = subprocess.Popen(
                command,
                cwd=working_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=environment,
            )
        except OSError as exc:
            self.process = None
            messagebox.showerror(APP_NAME, f"자막을 시작하지 못했습니다.\n{exc}")
            return
        self.status_var.set("모델을 준비하는 중…")
        self._set_action_state("running")
        assert self.process.stdout is not None
        assert self.process.stderr is not None
        threading.Thread(
            target=self._read_stream, args=(self.process.stdout, "caption"), daemon=True
        ).start()
        threading.Thread(
            target=self._read_stream, args=(self.process.stderr, "status"), daemon=True
        ).start()
        threading.Thread(target=self._wait_process, args=(self.process,), daemon=True).start()

    def _read_stream(self, stream: Any, event_type: str) -> None:
        for line in iter(stream.readline, ""):
            line = line.strip()
            if line:
                append_log(line, category=event_type)
                self.events.put((event_type, line))
        stream.close()

    def _wait_process(self, process: subprocess.Popen[str]) -> None:
        return_code = process.wait()
        self.events.put(("exited", str(return_code)))

    def stop(self) -> None:
        if self.process is None:
            return
        self.status_var.set("마지막 자막과 회의록을 정리하는 중… (강제 종료하려면 ⚡ 클릭)")
        self._set_action_state("finalizing")
        try:
            self.process.send_signal(signal.SIGINT)
        except ProcessLookupError:
            pass

    def force_stop(self) -> None:
        """Immediately kill the worker process without waiting for finalization."""
        if self.process is None:
            self._set_action_state("ready")
            return
        try:
            self.process.kill()
        except ProcessLookupError:
            pass
        self.process = None
        self._set_action_state("ready")
        self.status_var.set("강제 종료됨")

    def _poll_events(self) -> None:
        try:
            while True:
                event_type, value = self.events.get_nowait()
                if event_type == "caption":
                    if not value.startswith(
                        ("완료:", "구조화 결과:", "녹음 파일:", "화자별 회의록:")
                    ):
                        if value.startswith("PARTIAL:"):
                            self.overlay.set_partial(value[len("PARTIAL:"):].strip())
                        elif value.startswith("FINAL:"):
                            self.overlay.append_caption(value[len("FINAL:"):].strip())
                        else:
                            self.overlay.append_caption(value)
                        self.status_var.set("자막 인식 중")
                elif event_type == "status":
                    self.recent_status.append(value)
                    if any(x in value.lower() for x in ("huggingface_hub", "hf_transfer", "downloading", "download", "fetching", "model.safetensors")):
                        self.status_var.set("모델 다운로드 중... (최초 실행 시 약 3.4GB 다운로드, 수 분 소요)")
                        self.overlay.set_placeholder("모델 다운로드 중... 잠시 기다려 주세요")
                    else:
                        self.status_var.set(value[-100:])
                        if "MLX 컴파일러 워밍업" in value:
                            self.overlay.set_placeholder("모델 준비 중… 잠시 기다려 주세요")
                        elif "Silero VAD 로딩" in value:
                            self.overlay.set_placeholder("음성을 기다리는 중…")
                        elif value.startswith("오류:"):
                            self.overlay.set_placeholder("오류 발생 — 설정 창을 확인하세요")
                elif event_type == "exited":
                    return_code = int(value)
                    self.process = None
                    self._set_action_state("ready")
                    self.status_var.set("중지됨" if return_code == 0 else "오류로 종료됨")
                    append_log(f"worker exited code={return_code}")
                    if return_code != 0:
                        self.overlay.set_placeholder("오류 발생 — 설정 창을 확인하세요")
                        details = "\n".join(self.recent_status)
                        messagebox.showerror(
                            APP_NAME,
                            "자막 작업이 오류로 종료되었습니다.\n\n"
                            f"{details[-900:] or '상세 오류가 없습니다.'}\n\n"
                            f"로그: {LOG_PATH}",
                        )
        except queue.Empty:
            pass
        if not self._closing:
            self.after(40, self._poll_events)

    def _close(self) -> None:
        self._closing = True
        save_settings(self._collect_settings())
        if self.process is not None:
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass
        self.destroy()


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("Qwen Caption GUI는 현재 macOS에서만 지원합니다.")
    app = ControlPanel()
    app.mainloop()


if __name__ == "__main__":
    main()
