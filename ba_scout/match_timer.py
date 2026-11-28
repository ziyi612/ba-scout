"""Display and calibrate the Scout match clock."""

import re
import tkinter as tk
from tkinter import ttk

from .dialog_style import configure_dialog
from .theme import AMBER, BG, DANGER, FG, FONT, MUTED


_CLOCK_TIME = re.compile(r"([0-9]{1,3})[:：]([0-5][0-9])")


def _clock_seconds(value: str) -> int | None:
    match = _CLOCK_TIME.fullmatch(value.strip())
    if match is None:
        return None
    minutes, seconds = map(int, match.groups())
    return minutes * 60 + seconds


def parse_reminder(value: str) -> int | None:
    if not value.strip():
        return None
    seconds = _clock_seconds(value)
    if seconds:
        return seconds
    raise ValueError("请输入大于 0 的提醒时间，例如 2:30。")


def parse_elapsed(value: str) -> int:
    seconds = _clock_seconds(value)
    if seconds is None:
        raise ValueError("请输入游戏已进行的时间，例如 0:00 或 2:30。")
    return seconds


def format_elapsed(seconds: int) -> str:
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes:02}:{remainder:02}"


class MatchTimerWindow(tk.Toplevel):
    def __init__(self, parent, clock):
        super().__init__(parent)
        self.clock = clock
        self.title("对局计时")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        configure_dialog(self)

        panel = ttk.Frame(self, style="BA.TFrame", padding=(15, 8, 15, 12))
        panel.pack(fill="both", expand=True)
        self.elapsed = tk.StringVar(self, value="--:--")
        tk.Label(panel, textvariable=self.elapsed, bg=BG, fg=FG,
                 font=(FONT, 27, "bold")).pack(fill="x")
        self.phase_text = tk.StringVar(self, value="等待对局")
        ttk.Label(panel, textvariable=self.phase_text, style="Muted.BA.TLabel",
                  anchor="center").pack(fill="x", pady=(0, 7))

        controls = ttk.Frame(panel, style="BA.TFrame")
        controls.pack(fill="x")
        ttk.Label(controls, text="游戏已进行（分:秒）", style="BA.TLabel").grid(row=0, column=0, sticky="w")
        self.calibration_entry = ttk.Entry(controls, width=8, style="BA.TEntry")
        self.calibration_entry.insert(0, "0:00")
        self.calibration_entry.grid(row=0, column=1, padx=(6, 5))
        self.calibration_entry.bind("<Return>", self._calibrate)
        ttk.Button(controls, text="校准", style="Primary.BA.TButton",
                   command=self._calibrate).grid(row=0, column=2, sticky="ew")
        self.restore_button = ttk.Button(controls, text="恢复自动", style="BA.TButton",
                                         state="disabled", command=self._restore)
        self.restore_button.grid(row=0, column=3, padx=(5, 0))

        ttk.Label(controls, text="提醒（留空关闭）", style="BA.TLabel").grid(row=1, column=0, sticky="w", pady=(5, 0))
        self.reminder_value = tk.StringVar(self)
        self.reminder_entry = ttk.Entry(controls, textvariable=self.reminder_value, width=8, style="BA.TEntry")
        self.reminder_entry.grid(row=1, column=1, padx=(6, 5), pady=(5, 0))
        self.reminder_entry.bind("<Return>", self._set_reminder)
        ttk.Button(controls, text="保存", style="BA.TButton",
                   command=self._set_reminder).grid(row=1, column=2, sticky="ew", pady=(5, 0))
        self._displayed_reminder = None

        self.reminder_status = tk.Label(panel, bg=BG, fg=MUTED, font=(FONT, 10), height=1)
        self.reminder_status.pack(fill="x", pady=(7, 0))
        self.input_feedback = tk.StringVar(self)
        tk.Label(panel, textvariable=self.input_feedback, bg=BG, fg=DANGER,
                 font=(FONT, 10), height=1).pack(fill="x")

    def _apply_input(self, entry, parse, action):
        try:
            action(parse(entry.get()))
        except ValueError as exc:
            self.input_feedback.set(str(exc))
            entry.focus_set()
        else:
            self.input_feedback.set("")

    def _calibrate(self, _event=None):
        self._apply_input(self.calibration_entry, parse_elapsed, self.clock.calibrate)

    def _set_reminder(self, _event=None):
        self._apply_input(self.reminder_entry, parse_reminder, self.clock.set_reminder)

    def _restore(self):
        self.clock.restore_automatic()
        self.input_feedback.set("")

    def render(self, reading):
        """Present the shared clock. The overlay dispatches reminder sounds."""
        seconds = reading.remaining if reading.remaining is not None else reading.elapsed
        self.elapsed.set(format_elapsed(seconds) if seconds is not None else "--:--")
        self.phase_text.set(self._phase_label(reading))
        self.restore_button.state(["!disabled"] if reading.calibrated else ["disabled"])

        reminder = reading.reminder_seconds
        if reminder != self._displayed_reminder:
            self._displayed_reminder = reminder
            self.reminder_value.set(format_elapsed(reminder) if reminder is not None else "")
        if reminder is None:
            self.reminder_status.configure(text="", fg=MUTED)
        elif reading.reminded:
            self.reminder_status.configure(text=f"已提醒 · {format_elapsed(reminder)}", fg=AMBER)
        else:
            self.reminder_status.configure(text=f"将在 {format_elapsed(reminder)} 提醒", fg=MUTED)

    @staticmethod
    def _phase_label(reading):
        if reading.phase == "ended":
            return "对局已结束"
        if reading.phase == "reconnecting":
            if reading.remaining is not None:
                return "重连中 · 预计距开局"
            if reading.elapsed is None:
                return "重连中 · 开局时间待校准"
            return "重连中 · 继续计时"
        if reading.remaining is not None:
            return "准备阶段 · 预计距开局"
        if reading.calibrated and reading.elapsed is not None:
            return "已手动校准"
        if reading.elapsed is not None:
            return "对局进行中 · 按日志计时"
        return {
            "waiting": "等待正式开局",
            "loading": "等待场景加载",
            "playing": "开局时间待校准",
        }.get(reading.phase, "等待对局")
