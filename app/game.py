"""Game logic for Twin on Trial: rooms, players, answers and scoring.

Pure Python with no web code, so it is easy to test. All state lives in memory:
a room disappears when the server restarts or after it has been idle for a while.
"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Optional

ROOM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ"   # no I or O, to avoid confusion with 1 and 0
TIME_LIMIT = 25          # seconds per question: the server rejects answers after this
GRACE = 1.5              # allowance for network delay
MAX_ROOMS = 300
MAX_PLAYERS = 150
ROOM_TTL = 3 * 60 * 60   # remove rooms idle for 3 hours
POLL_POINTS = 20         # points for taking part in an opinion poll or a split question


class GameError(Exception):
    """An error that is safe to show to the user."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Player:
    name: str
    joined: float
    score: int = 0


@dataclass
class Answer:
    choice: Optional[int] = None
    split: Optional[list[float]] = None
    points: int = 0


@dataclass
class Room:
    code: str
    host_token: str
    questions: dict
    created: float = field(default_factory=time.time)
    touched: float = field(default_factory=time.time)
    phase: str = "lobby"                     # lobby | question | reveal | leaderboard | end
    order: list[str] = field(default_factory=list)
    index: int = -1
    opened_at: float = 0.0
    players: dict[str, Player] = field(default_factory=dict)
    answers: dict[str, dict[str, Answer]] = field(default_factory=dict)

    # ---------- helpers ----------
    def current(self) -> Optional[dict]:
        if 0 <= self.index < len(self.order):
            return self.questions[self.order[self.index]]
        return None

    def ranking(self) -> list[str]:
        return sorted(self.players, key=lambda pid: (-self.players[pid].score, self.players[pid].joined))

    def leaderboard(self, n: int = 10) -> list[dict]:
        return [{"name": self.players[p].name, "score": self.players[p].score} for p in self.ranking()[:n]]

    # ---------- player actions ----------
    def join(self, name: str) -> str:
        name = " ".join(str(name).split())[:24]
        if not name:
            raise GameError("Please enter a nickname.")
        if len(self.players) >= MAX_PLAYERS:
            raise GameError("This room is full.")
        pid = secrets.token_urlsafe(12)
        self.players[pid] = Player(name=name, joined=time.time())
        return pid

    def answer(self, pid: str, choice: Optional[int] = None, split: Optional[list[float]] = None) -> int:
        q = self.current()
        if self.phase != "question" or q is None:
            raise GameError("Answers are closed for this question.")
        if pid not in self.players:
            raise GameError("Please join the room again.", 404)
        qa = self.answers.setdefault(q["id"], {})
        if pid in qa:
            return qa[pid].points                     # first answer counts
        if time.time() - self.opened_at > TIME_LIMIT + GRACE:
            raise GameError("Time is up: answers for this question are closed.", 409)
        n = len(q["options"])
        if q["type"] == "split":
            if not split or len(split) != n or any((not isinstance(v, (int, float))) or v < 0 for v in split):
                raise GameError("Please give a value for every party.")
            total = float(sum(split))
            if total <= 0:
                raise GameError("Give at least one party some responsibility.")
            norm = [round(100 * v / total, 1) for v in split]
            ans = Answer(split=norm, points=POLL_POINTS)
        else:
            if not isinstance(choice, int) or not 0 <= choice < n:
                raise GameError("Please pick one of the options.")
            points = 0
            if q.get("answer") is None:
                points = POLL_POINTS
            elif choice == q["answer"]:
                elapsed = time.time() - self.opened_at
                points = 100 + round(50 * max(0.0, 1 - min(elapsed, TIME_LIMIT) / TIME_LIMIT))
            ans = Answer(choice=choice, points=points)
        qa[pid] = ans
        self.players[pid].score += ans.points
        return ans.points

    # ---------- host actions ----------
    def control(self, action: str, quick: bool = False) -> None:
        if action == "start":
            all_q = list(self.questions.values())
            self.order = [q["id"] for q in all_q if q.get("quick") or not quick]
            self.index, self.phase, self.opened_at, self.answers = 0, "question", time.time(), {}
            for p in self.players.values():
                p.score = 0
        elif action == "reveal":
            if self.phase == "question":
                self.phase = "reveal"
        elif action == "leaderboard":
            if self.phase in ("reveal", "question"):
                self.phase = "leaderboard"
        elif action == "next":
            if self.phase == "lobby":
                raise GameError("Start the game first.")
            if self.index + 1 < len(self.order):
                self.index += 1
                self.phase, self.opened_at = "question", time.time()
            else:
                self.phase = "end"
        elif action == "end":
            self.phase = "end"
        elif action == "lobby":
            self.phase, self.order, self.index, self.answers = "lobby", [], -1, {}
            for p in self.players.values():
                p.score = 0
        else:
            raise GameError("Unknown action.")

    # ---------- views ----------
    def results(self, q: dict) -> dict:
        qa = self.answers.get(q["id"], {})
        n = len(q["options"])
        if q["type"] == "split":
            avg = [0.0] * n
            if qa:
                for a in qa.values():
                    for i, v in enumerate(a.split or []):
                        avg[i] += v
                avg = [round(v / len(qa), 1) for v in avg]
            return {"average": avg, "count": len(qa)}
        counts = [0] * n
        for a in qa.values():
            counts[a.choice] += 1
        return {"counts": counts, "count": len(qa)}

    def report(self) -> list[dict]:
        rows = []
        for qid in self.order[: self.index + 1]:
            q = self.questions[qid]
            qa = self.answers.get(qid, {})
            row = {"qid": qid, "answers": len(qa), "correctPct": None}
            if q["type"] == "choice" and q.get("answer") is not None and qa:
                right = sum(1 for a in qa.values() if a.choice == q["answer"])
                row["correctPct"] = round(100 * right / len(qa))
            rows.append(row)
        return rows

    def snapshot(self, pid: Optional[str] = None, host: bool = False) -> dict:
        q = self.current()
        qa = self.answers.get(q["id"], {}) if q else {}
        show = self.phase in ("reveal", "leaderboard", "end")
        out = {
            "code": self.code, "phase": self.phase, "index": self.index, "total": len(self.order),
            "qid": q["id"] if q else None, "players": len(self.players), "answered": len(qa),
            "timeLimit": TIME_LIMIT, "openedAt": self.opened_at, "now": time.time(),
        }
        if q and (show or host):
            out["results"] = self.results(q)
        if show:
            out["leaderboard"] = self.leaderboard()
        if self.phase == "end":
            out["report"] = self.report()
        if host:
            out["names"] = [p.name for p in sorted(self.players.values(), key=lambda p: p.joined)][-60:]
        if pid is not None:
            player = self.players.get(pid)
            if player is None:
                out["you"] = None
            else:
                mine = qa.get(pid)
                out["you"] = {
                    "name": player.name, "score": player.score,
                    "answered": mine is not None,
                    "choice": mine.choice if mine else None,
                    "split": mine.split if mine else None,
                    "gained": mine.points if (mine and self.phase != "question") else None,
                    "rank": self.ranking().index(pid) + 1,
                }
        return out


class RoomManager:
    def __init__(self, questions: list[dict]):
        self.questions = {q["id"]: q for q in questions}
        self.rooms: dict[str, Room] = {}

    def _cleanup(self) -> None:
        now = time.time()
        for code in [c for c, r in self.rooms.items() if now - r.touched > ROOM_TTL]:
            del self.rooms[code]

    def create(self) -> Room:
        self._cleanup()
        if len(self.rooms) >= MAX_ROOMS:
            raise GameError("Too many games are running. Try again later.", 503)
        for _ in range(50):
            code = "".join(secrets.choice(ROOM_ALPHABET) for _ in range(4))
            if code not in self.rooms:
                break
        else:
            raise GameError("Could not create a room. Try again.", 503)
        room = Room(code=code, host_token=secrets.token_urlsafe(16), questions=self.questions)
        self.rooms[code] = room
        return room

    def get(self, code: str) -> Room:
        room = self.rooms.get(str(code).upper().strip())
        if room is None:
            raise GameError("Room not found. Check the code.", 404)
        room.touched = time.time()
        return room

    def check_host(self, room: Room, token: Optional[str]) -> None:
        if not token or not secrets.compare_digest(token, room.host_token):
            raise GameError("Only the host can do that.", 403)
