"""Clock-specific behavior in the normal incremental log watcher."""
from datetime import datetime
from pathlib import Path
import os
import tempfile
import unittest

from ba_scout.roster import LogWatcher


SCRATCH = Path(__file__).resolve().parents[1] / "work" / "clock-log-tests"


def record(seconds, message):
    at = datetime(2026, 11, 27, 21, seconds // 60, seconds % 60)
    return f"[{at.isoformat(sep=' ', timespec='milliseconds')}]\n{message}\n\n"


def room(seconds, room_type, fight="1001", status="WaitClients", action="Entered", cause=None):
    message = (f"Log: [NET_ROOM] Network lifecycle | Stage=Game | Action={action} | "
               f"RoomType={room_type} | FightId={fight} | Status={status}")
    if cause is not None:
        message += f" | Cause={cause}"
    return record(seconds, message)


def normal(fight="1001"):
    return (room(0, "WaitingRoom", fight)
            + record(1, "Log: Start loading battle... map: Test, scenario: -")
            + record(2, f"Log: FID:{fight} (sample)")
            + room(9, "GameRoom", fight)
            + record(10, "Log: Scenario controller loaded"))


def reconnect(fight="1001"):
    return (record(81, "Log: Start reconnect to battle")
            + room(82, "WaitingRoom", fight, status="InProcess")
            + record(83, f"Log: FID:{fight} (sample)")
            + record(90, "Log: Scenario controller loaded")
            + room(91, "GameRoom", fight, status="InProcess"))


class ClockWatcherTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True, parents=True)
        self.temp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.path = self.directory / "Gamelog__2026_11_27__21_00.log"
        self.path.touch()
        self.start = datetime(2026, 11, 27, 21, 1, 10).timestamp()

    def watcher(self, include_existing=False):
        return LogWatcher(str(self.directory), include_existing=include_existing, track_clock=True)

    def append(self, text):
        with self.path.open("ab") as handle:
            handle.write(text.encode("utf-8"))

    def clocks(self, watcher):
        return [event for event in watcher.poll_events() if event["type"] == "clock"]

    def test_starts_at_scene_plus_sixty_and_keeps_first_scene(self):
        watcher = self.watcher()
        self.clocks(watcher)
        self.append(normal() + record(15, "Log: Scenario controller loaded"))
        events = self.clocks(watcher)
        self.assertEqual([e["phase"] for e in events], ["waiting", "loading", "playing"])
        self.assertEqual(events[-1]["start_at"], self.start)
        self.assertEqual(events[-1]["fight_id"], "1001")

    def test_initial_snapshot_only_restores_final_active_clock(self):
        self.append(normal())
        events = self.clocks(self.watcher())
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["start_at"], self.start)
        self.assertTrue(events[0]["startup"])

    def test_startup_lobby_explicitly_clears_active_view(self):
        self.append(normal() + record(12, "Log: Init lobby screen"))
        events = self.clocks(self.watcher())
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["phase"], events[0]["fight_id"], events[0]["start_at"]),
                         ("idle", None, None))
        self.assertTrue(events[0]["startup"])

    def test_reconnect_before_scene_in_same_file_restores_known_anchor(self):
        watcher = self.watcher()
        self.clocks(watcher)
        self.append(normal())
        self.clocks(watcher)
        self.append(room(80, "GameRoom", status="InProcess", action="Exited", cause="ConnectionLost") + reconnect())
        events = self.clocks(watcher)
        self.assertEqual((events[0]["phase"], events[0]["start_at"]), ("reconnecting", self.start))
        self.assertTrue(any(e["phase"] == "reconnecting" and e["fight_id"] is None for e in events))
        self.assertEqual((events[-1]["phase"], events[-1]["fight_id"], events[-1]["start_at"]),
                         ("playing", "1001", self.start))

    def test_rotation_retains_anchor_only_for_same_match(self):
        watcher = self.watcher()
        self.clocks(watcher)
        self.append(normal())
        self.clocks(watcher)
        fresh = self.directory / "Gamelog__2026_11_27__21_01.log"
        fresh.write_text(reconnect(), encoding="utf-8")
        mtime = self.path.stat().st_mtime_ns + 2_000_000_000
        os.utime(fresh, ns=(mtime, mtime))
        events = self.clocks(watcher)
        self.assertEqual(events[0]["phase"], "idle")
        self.assertEqual((events[-1]["fight_id"], events[-1]["start_at"]), ("1001", self.start))
        newer = self.directory / "Gamelog__2026_11_27__21_02.log"
        newer.write_text(reconnect("1002"), encoding="utf-8")
        os.utime(newer, ns=(mtime + 2_000_000_000, mtime + 2_000_000_000))
        events = self.clocks(watcher)
        self.assertEqual((events[-1]["phase"], events[-1]["fight_id"], events[-1]["start_at"]),
                         ("playing", "1002", None))

    def test_legacy_reconnect_binds_fid_without_creating_anchor_after_room(self):
        self.append(record(80, "Log: Start reconnect to battle...")
                    + record(81, "Log: FID:1002 (sample)")
                    + record(82, "Log: [NET_ROOM] GameRoom entered, fight id: 1002")
                    + record(90, "Log: Scenario controller loaded"))
        events = self.clocks(self.watcher(include_existing=True))
        self.assertEqual((events[-1]["phase"], events[-1]["fight_id"], events[-1]["start_at"]),
                         ("playing", "1002", None))

    def test_reconnect_status_alone_prevents_new_anchor(self):
        self.append(room(81, "GameRoom", fight="1002", status="InProcess")
                    + record(90, "Log: Scenario controller loaded"))
        events = self.clocks(self.watcher())
        self.assertEqual([(e["phase"], e["fight_id"], e["start_at"]) for e in events],
                         [("playing", "1002", None)])

    def test_bare_game_room_without_prior_normal_loading_cannot_start(self):
        self.append(record(5, "Log: [NET_ROOM] GameRoom entered, fight id: 1001")
                    + record(10, "Log: Scenario controller loaded"))
        events = self.clocks(self.watcher())
        self.assertEqual([(e["phase"], e["start_at"]) for e in events], [("loading", None)])

    def test_old_log_with_bare_waiting_and_normal_loading_can_start(self):
        self.append(record(0, "Log: [NET_ROOM] WaitingRoom entered, fight id: 1001")
                    + record(1, "Log: Start loading battle... map: Test, scenario: -")
                    + record(5, "Log: [NET_ROOM] GameRoom entered, fight id: 1001")
                    + record(10, "Log: Scenario controller loaded"))
        events = self.clocks(self.watcher())
        self.assertEqual(events[-1]["start_at"], self.start)

    def test_scene_before_room_or_in_continuation_or_wrong_level_is_ignored(self):
        watcher = self.watcher()
        self.clocks(watcher)
        self.append(room(0, "WaitingRoom")
                    + record(1, "Log: Scenario controller loaded")
                    + room(4, "GameRoom")
                    + record(5, "Warning: multiline\nLog: Scenario controller loaded")
                    + record(6, "Error: Scenario controller loaded"))
        self.assertEqual([e["phase"] for e in self.clocks(watcher)], ["waiting", "loading"])

    def test_end_before_start_cancels_and_duplicate_end_is_ignored(self):
        watcher = self.watcher()
        self.clocks(watcher)
        self.append(normal()
                    + record(22, "Log: [NET_ROOM] Network traffic history | Cause=MatchEnded | FightId=9999")
                    + room(23, "GameRoom", "9999", status="End", action="Exited")
                    + record(23, "Log: [NET_ROOM] GameRoom exited")
                    + record(30, "Log: [NET_ROOM] Network traffic history | Cause=MatchEnded | FightId=1001")
                    + room(31, "GameRoom", status="End", action="Exited")
                    + record(32, "Log: Scenario controller loaded"))
        events = self.clocks(watcher)
        self.assertEqual([e["phase"] for e in events], ["waiting", "loading", "playing", "ended"])
        self.assertEqual(events[-1]["log_timestamp"], "2026-11-27 21:00:30.000")
        self.assertIsNone(events[-1]["start_at"])

    def test_clock_stream_is_opt_in(self):
        watcher = LogWatcher(str(self.directory))
        self.append(normal())
        self.assertTrue(all(event["type"] != "clock" for event in watcher.poll_events()))


if __name__ == "__main__":
    unittest.main()
