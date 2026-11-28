"""Maintain the current match's clock independently of the timer window."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
import logging
import math
from pathlib import Path
import time
from typing import Callable

from .settings import atomic_json


@dataclass
class _Anchor:
    fight_id: str
    start_at: float
    automatic_start_at: float | None
    calibrated: bool = False
    reminded: bool = False


@dataclass(frozen=True)
class ClockReading:
    phase: str
    elapsed: int | None
    remaining: int | None
    calibrated: bool
    reminder_seconds: int | None
    reminded: bool
    alarm_due: bool = False


def _epoch(value: object) -> float | None:
    if type(value) in (int, float) and 0 < value < 1e12:
        return float(value)
    return None


class MatchClock:
    def __init__(self, path: Path | None = None, now: Callable[[], float] = time.time):
        self.path = path
        self.now = now
        self.phase = "idle"
        self.fight_id: str | None = None
        self.reminder_seconds: int | None = None
        self._saved: _Anchor | None = None
        self._active: _Anchor | None = None
        self._manual_start: float | None = None
        self._manual_reminded = False
        self._ended_elapsed: int | None = None
        self._load()

    def _load(self):
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            logging.warning("Could not read the match clock state", exc_info=True)
            return
        if not isinstance(data, dict):
            return
        reminder = data.get("reminder_seconds")
        if type(reminder) is int and reminder > 0:
            self.reminder_seconds = reminder
        anchor = data.get("anchor")
        if not isinstance(anchor, dict):
            return
        fight_id = anchor.get("fight_id")
        start = _epoch(anchor.get("start_at"))
        if isinstance(fight_id, str) and fight_id.isdecimal() and start is not None:
            self._saved = _Anchor(fight_id, start, _epoch(anchor.get("automatic_start_at")),
                                  anchor.get("calibrated") is True, anchor.get("reminded") is True)

    def _save(self):
        if self.path is None:
            return
        try:
            atomic_json(self.path, {
                "reminder_seconds": self.reminder_seconds,
                "anchor": asdict(self._saved) if self._saved is not None else None,
            })
        except (OSError, ValueError):
            logging.warning("Could not save the match clock state", exc_info=True)

    def observe(self, event: dict):
        phase = event["phase"]
        fight_id = event.get("fight_id")
        if phase == "ended":
            self._end(fight_id, event.get("log_timestamp"))
            return
        if phase == "idle":
            self.phase = phase
            self.fight_id = None
            self._active = None
            self._ended_elapsed = None
            return
        if fight_id is None and phase == "reconnecting":
            self.phase = phase
            return
        if fight_id != self.fight_id:
            manual_for_reconnect = (self.fight_id is None and self.phase == "reconnecting"
                                    and phase in {"reconnecting", "playing"} and self._manual_start is not None)
            self.fight_id = fight_id
            self._active = self._saved if self._saved and self._saved.fight_id == fight_id else None
            if manual_for_reconnect and fight_id is not None:
                automatic = self._active.automatic_start_at if self._active else None
                reminded = self._manual_reminded or bool(self._active and self._active.reminded)
                self._set_anchor(_Anchor(fight_id, self._manual_start, automatic, True, reminded))
            self._manual_start = None
            self._manual_reminded = False
        self.phase = phase
        self._ended_elapsed = None
        start = _epoch(event.get("start_at"))
        if fight_id is not None and start is not None:
            if self._active is None:
                self._set_anchor(_Anchor(fight_id, start, start))
            elif self._active.automatic_start_at is None:
                self._active.automatic_start_at = start
                self._save()

    def _end(self, fight_id: str | None, timestamp: str | None):
        if self.fight_id is not None and fight_id != self.fight_id:
            return
        if self._active is not None:
            try:
                end = datetime.fromisoformat(timestamp).timestamp()
            except (ValueError, TypeError, OSError, OverflowError):
                end = self.now()
            self._ended_elapsed = max(0, int(end - self._active.start_at))
        if self._saved is not None and self._saved.fight_id == fight_id:
            self._saved = None
            self._save()
        self.phase = "ended"
        self.fight_id = None
        self._active = None
        self._manual_start = None
        self._manual_reminded = False

    def _set_anchor(self, anchor: _Anchor):
        self._active = self._saved = anchor
        self._save()

    def calibrate(self, seconds: int):
        if type(seconds) is not int or seconds < 0:
            raise ValueError("已进行时间须为非负整秒。")
        start = self.now() - seconds
        if self.fight_id is None:
            self._manual_start = start
            return
        automatic = self._active.automatic_start_at if self._active else None
        reminded = bool(self._active and self._active.reminded)
        self._set_anchor(_Anchor(self.fight_id, start, automatic, True, reminded))

    def restore_automatic(self):
        if self._manual_start is not None:
            self._manual_start = None
            self._manual_reminded = False
        if self._active is None or not self._active.calibrated:
            return
        if self._active.automatic_start_at is None:
            self._active = self._saved = None
        else:
            self._active.start_at = self._active.automatic_start_at
            self._active.calibrated = False
        self._save()

    def set_reminder(self, seconds: int | None):
        if seconds is not None and (type(seconds) is not int or seconds <= 0):
            raise ValueError("提醒时间须为正整秒。")
        if self.reminder_seconds != seconds:
            self.reminder_seconds = seconds
            self._save()

    def tick(self) -> ClockReading:
        anchor = self._active
        manual = self._manual_start
        phase = self.phase
        start = anchor.start_at if anchor is not None else manual
        elapsed = self._ended_elapsed
        remaining = None
        reminded = anchor.reminded if anchor is not None else self._manual_reminded
        due = False
        if start is not None:
            delta = self.now() - start
            if delta < 0:
                remaining = math.ceil(-delta)
                elapsed = None
            else:
                elapsed = int(delta)
                due = not reminded and self.reminder_seconds is not None and elapsed >= self.reminder_seconds
                if due:
                    reminded = True
                    if anchor is not None:
                        anchor.reminded = True
                        self._save()
                    else:
                        self._manual_reminded = True
            if phase in {"idle", "ended"} and manual is not None:
                phase = "playing"
        return ClockReading(phase, elapsed, remaining, bool(manual is not None or anchor and anchor.calibrated),
                            self.reminder_seconds, reminded, due)
