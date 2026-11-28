from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from ba_scout.match_clock import MatchClock
from ba_scout.settings import ROOT


def event(phase, fight_id=None, start_at=None, log_timestamp=None):
    return {"phase": phase, "fight_id": fight_id, "start_at": start_at, "log_timestamp": log_timestamp}


class MatchClockTests(unittest.TestCase):
    def setUp(self):
        self.now = 1700000400.0
        self.clock = MatchClock(now=lambda: self.now)

    def test_automatic_countdown_crosses_zero_without_a_window_or_new_log(self):
        self.clock.observe(event("waiting", "123"))
        self.assertIsNone(self.clock.tick().elapsed)
        self.clock.observe(event("loading", "123"))
        self.clock.observe(event("playing", "123", self.now + 60))
        self.assertEqual(self.clock.tick().remaining, 60)
        self.now += 59.5
        self.assertEqual(self.clock.tick().remaining, 1)
        self.assertIsNone(self.clock.tick().elapsed)
        self.now += .5
        self.assertEqual(self.clock.tick().elapsed, 0)
        self.assertIsNone(self.clock.tick().remaining)
        self.now += 90
        self.assertEqual(self.clock.tick().elapsed, 90)

    def test_timed_reconnect_keeps_anchor_and_one_alarm(self):
        self.clock.set_reminder(30)
        start = self.now
        self.clock.observe(event("playing", "123", start))
        self.now += 35
        self.assertTrue(self.clock.tick().alarm_due)
        self.clock.observe(event("reconnecting", "123"))
        self.now += 15
        self.assertEqual(self.clock.tick().elapsed, 50)
        self.clock.observe(event("playing", "123", self.now + 60))
        self.assertEqual(self.clock.tick().elapsed, 50)
        self.assertFalse(self.clock.tick().alarm_due)

    def test_restart_matches_fight_and_restores_calibrated_anchor_and_alarm(self):
        scratch = ROOT / "work"
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            path = Path(directory) / "clock.json"
            clock = MatchClock(path, now=lambda: self.now)
            clock.set_reminder(120)
            clock.observe(event("playing", "123", self.now - 100))
            clock.calibrate(163)
            self.assertTrue(clock.tick().alarm_due)
            self.now += 45
            clock = MatchClock(path, now=lambda: self.now)
            clock.observe(event("idle"))
            self.assertIsNone(clock.tick().elapsed)
            clock.observe(event("reconnecting"))
            self.assertIsNone(clock.tick().elapsed)
            clock.observe(event("reconnecting", "123"))
            reading = clock.tick()
            self.assertTrue(reading.calibrated)
            self.assertEqual(reading.elapsed, 208)
            self.assertTrue(reading.reminded)
            self.assertFalse(reading.alarm_due)
            clock.restore_automatic()
            self.assertEqual(clock.tick().elapsed, 145)
            self.assertFalse(clock.tick().calibrated)
            self.assertFalse(clock.tick().alarm_due)
            clock.observe(event("waiting", "456"))
            self.assertIsNone(clock.tick().elapsed)

    def test_late_reconnect_without_start_allows_manual_calibration(self):
        self.clock.observe(event("reconnecting", "123"))
        self.assertIsNone(self.clock.tick().elapsed)
        self.clock.calibrate(210)
        self.now += 30
        self.clock.observe(event("playing", "123"))
        self.assertTrue(self.clock.tick().calibrated)
        self.assertEqual(self.clock.tick().elapsed, 240)
        self.clock.restore_automatic()
        self.assertIsNone(self.clock.tick().elapsed)

    def test_calibration_during_unresolved_reconnect_binds_after_id(self):
        self.clock.observe(event("reconnecting"))
        self.clock.calibrate(25)
        self.now += 2
        self.clock.observe(event("reconnecting", "123"))
        self.assertTrue(self.clock.tick().calibrated)
        self.assertEqual(self.clock.tick().elapsed, 27)

    def test_end_uses_log_time_and_next_match_rearms_reminder(self):
        start = self.now
        self.clock.set_reminder(20)
        self.clock.observe(event("playing", "123", start))
        self.now += 50
        self.assertTrue(self.clock.tick().alarm_due)
        old_end = datetime.fromtimestamp(start + 30).isoformat()
        self.clock.observe(event("ended", "456", log_timestamp=old_end))
        self.assertEqual(self.clock.tick().elapsed, 50)
        self.clock.observe(event("ended", "123", log_timestamp=old_end))
        self.assertEqual(self.clock.tick().elapsed, 30)
        self.assertEqual(self.clock.tick().phase, "ended")
        self.now += 40
        self.assertEqual(self.clock.tick().elapsed, 30)
        self.clock.observe(event("playing", "456", self.now))
        self.now += 21
        self.assertTrue(self.clock.tick().alarm_due)

    def test_cancellation_in_countdown_never_rings(self):
        self.clock.set_reminder(12)
        self.clock.observe(event("playing", "123", self.now + 60))
        self.now += 30
        self.clock.observe(event("ended", "123"))
        self.now += 100
        self.assertFalse(self.clock.tick().alarm_due)

    def test_manual_timer_still_works_outside_match_and_can_be_reset(self):
        self.clock.calibrate(0)
        self.assertEqual(self.clock.tick().elapsed, 0)
        self.assertTrue(self.clock.tick().calibrated)
        self.now += 15
        self.assertEqual(self.clock.tick().elapsed, 15)
        self.clock.restore_automatic()
        self.assertIsNone(self.clock.tick().elapsed)
