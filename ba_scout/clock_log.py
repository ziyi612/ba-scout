"""Identify a live match and its clock from timestamped game log records."""
from __future__ import annotations

from datetime import datetime


_DEPLOYMENT_SECONDS = 60
_LIFECYCLE = "Log: [NET_ROOM] Network lifecycle |"
_TRAFFIC = "Log: [NET_ROOM] Network traffic history |"
_REJOIN_STATUSES = {"DeploymentPhase", "InProcess"}


def _epoch(timestamp: str) -> float | None:
    try:
        value = datetime.fromisoformat(timestamp)
        # Game logs use local wall time.
        if value.tzinfo is None:
            return value.timestamp()
    except (ValueError, OSError, OverflowError):
        pass
    return None


def _fields(message: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in message.strip().split(" | ") if "=" in part)


def _fight(value: str | None) -> str | None:
    return value if value and len(value) <= 20 and value.isascii() and value.isdecimal() and value.strip("0") else None


class ClockLog:
    def __init__(self, known: tuple[str, float] | None = None) -> None:
        self.known = known
        self.fight_id: str | None = None
        self.phase = "idle"
        self.timestamp = ""
        self._record_header = False
        self._at = ""
        self._rejoin = False
        self._reconnect_hint = False
        self._clear_room_evidence()
        self._old_exit_at: float | None = None

    @property
    def start_at(self) -> float | None:
        if self.known is not None and self.known[0] == self.fight_id:
            return self.known[1]
        return None

    def consume(self, message: str, timestamp: str | None = None) -> bool:
        """Return whether the current state changed on this complete log line."""
        if timestamp is not None:
            self._record_header = True
            self._at = timestamp
            return False
        if not self._record_header:
            return False
        self._record_header = False
        before = (self.phase, self.fight_id, self.start_at)
        self._message(message.rstrip())
        if before == (self.phase, self.fight_id, self.start_at):
            return False
        self.timestamp = self._at
        return True

    def _clear_room_evidence(self):
        self._game_room = False
        self._normal_waiting = False
        self._normal_loading = False
        self._normal_status = False

    def _switch_fight(self, fight_id: str, rejoin: bool):
        self.fight_id = fight_id
        self.phase = "reconnecting" if rejoin else "waiting"
        self._rejoin = rejoin
        self._reconnect_hint = False
        self._clear_room_evidence()

    def _enter(self, room: str, fight_id: str | None, status: str | None = None):
        if fight_id is None:
            return
        if status == "End":
            self._end(fight_id)
            return
        rejoin = self._reconnect_hint or status in _REJOIN_STATUSES
        if fight_id != self.fight_id:
            self._switch_fight(fight_id, rejoin)
        elif self.phase == "ended":
            return
        else:
            self._rejoin |= rejoin
        self._normal_status |= status == "WaitClients"
        if room == "GameRoom":
            self._game_room = True
            self.phase = "playing" if self._rejoin or self.start_at is not None else "loading"
        elif self._rejoin:
            self.phase = "reconnecting"
        else:
            self._normal_waiting = True

    def _end(self, fight_id: str | None):
        if fight_id is None or self.fight_id not in {None, fight_id}:
            return
        self.fight_id = fight_id
        self.phase = "ended"
        if self.known is not None and self.known[0] == fight_id:
            self.known = None

    def _leave(self):
        if self.fight_id is not None and self.phase != "ended":
            self.phase = "reconnecting"
            self._rejoin = True

    def _structured(self, fields: dict[str, str]):
        room = fields.get("RoomType")
        if room not in {"WaitingRoom", "GameRoom"}:
            return
        fight_id = _fight(fields.get("FightId"))
        status = fields.get("Status")
        action = fields.get("Action")
        cause = fields.get("Cause")
        if action == "Entered":
            self._enter(room, fight_id, status)
        elif action == "Exited":
            if fight_id is not None and self.fight_id not in {None, fight_id}:
                if room == "GameRoom":
                    self._old_exit_at = _epoch(self._at)
                return
            if status == "End" or cause == "MatchEnded":
                self._end(fight_id or self.fight_id)
            elif room == "GameRoom" or cause in {"ConnectionLost", "ServiceDisposed"}:
                self._leave()

    def _message(self, message: str):
        old_exit, self._old_exit_at = self._old_exit_at, None
        if message.startswith(_LIFECYCLE):
            self._structured(_fields(message[len(_LIFECYCLE):]))
        elif message.startswith(_TRAFFIC):
            fields = _fields(message[len(_TRAFFIC):])
            if fields.get("Cause") == "MatchEnded":
                self._end(_fight(fields.get("FightId")) or self.fight_id)
        elif message in {"Log: Start reconnect to battle", "Log: Start reconnect to battle..."}:
            self.fight_id = None
            self.phase = "reconnecting"
            self._reconnect_hint = True
        elif message.startswith("Log: Start loading battle"):
            if self.phase == "waiting":
                self._normal_loading = self._normal_waiting
                self.phase = "loading"
        elif message.startswith("Log: FID:"):
            fight_id = _fight(message.removeprefix("Log: FID:").partition(" ")[0])
            if fight_id is not None and self._reconnect_hint:
                self._switch_fight(fight_id, True)
            elif fight_id is not None and self.phase == "loading" and self.fight_id != fight_id:
                self._switch_fight(fight_id, False)
                self.phase = "loading"
        elif message == "Log: Scenario controller loaded":
            normal = self._normal_status or self._normal_loading
            if self.phase == "loading" and self.fight_id is not None and self._game_room and normal and not self._rejoin:
                loaded_at = _epoch(self._at)
                if loaded_at is not None:
                    self.known = (self.fight_id, loaded_at + _DEPLOYMENT_SECONDS)
                    self.phase = "playing"
        elif message == "Log: [NET_ROOM] GameRoom exited":
            current = _epoch(self._at)
            if old_exit is None or current is None or not 0 <= current - old_exit <= 1:
                self._leave()
        elif message.startswith(("Log: Init lobby screen", "Log: [LOBBY] Enter to lobby")):
            self.phase = "idle"
            self.fight_id = None
            self._rejoin = False
            self._reconnect_hint = False
            self._clear_room_evidence()
        else:
            for room in ("WaitingRoom", "GameRoom"):
                prefix = f"Log: [NET_ROOM] {room} entered, fight id: "
                if message.startswith(prefix):
                    self._enter(room, _fight(message.removeprefix(prefix).partition(" ")[0]))
                    break
