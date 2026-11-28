from types import SimpleNamespace
import unittest

from ba_scout.match_timer import MatchTimerWindow, format_elapsed, parse_elapsed, parse_reminder


class MatchTimerTests(unittest.TestCase):
    def test_parses_optional_reminder(self):
        self.assertIsNone(parse_reminder(" "))
        self.assertEqual(parse_reminder("2:30"), 150)
        self.assertEqual(parse_reminder(" 100：01 "), 6001)
        for invalid in ("0:00", "1:60", "-1:01", "2:3", "90"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    parse_reminder(invalid)

    def test_calibration_accepts_zero_and_requires_a_valid_time(self):
        self.assertEqual(parse_elapsed("0:00"), 0)
        self.assertEqual(parse_elapsed(" 2：30 "), 150)
        for invalid in ("", "1:60", "-1:01", "2:3", "90"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    parse_elapsed(invalid)

    def test_reconnect_labels_distinguish_running_clock_and_missing_start(self):
        reading = SimpleNamespace(phase="reconnecting", elapsed=None, remaining=None, calibrated=False)
        self.assertEqual(MatchTimerWindow._phase_label(reading), "重连中 · 开局时间待校准")
        reading.elapsed = 150
        self.assertEqual(MatchTimerWindow._phase_label(reading), "重连中 · 继续计时")
        reading.elapsed, reading.remaining = None, 24
        self.assertEqual(MatchTimerWindow._phase_label(reading), "重连中 · 预计距开局")

    def test_formatting_keeps_minutes_above_one_hour(self):
        self.assertEqual(format_elapsed(6291), "104:51")
