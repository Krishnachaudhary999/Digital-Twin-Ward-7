"""Storage for ranked Arena runs and leagues.

* On Render, set DATABASE_URL to a Postgres connection string (for example from Neon).
* Locally, with no DATABASE_URL, a SQLite file is used: data/twin.db.

What is stored: a nickname, the game choices and timings, and scores.
What is NOT stored: e-mail addresses, IP addresses, real names (unless a player types one as a nickname).
Secret tokens are stored only as SHA-256 hashes, so a database leak does not let anyone take over a run.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Optional

from sqlalchemy import (Boolean, Column, Float, Integer, MetaData, String, Table, Text, and_, create_engine,
                        delete, func, insert, select, update)
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("uvicorn.error")
RETENTION_DAYS = float(os.getenv("RETENTION_DAYS", "30"))
LEAGUE_HOURS = float(os.getenv("LEAGUE_HOURS", "12"))


def database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        (ROOT / "data").mkdir(exist_ok=True)
        return f"sqlite:///{ROOT / 'data' / 'twin.db'}"
    # Neon and Render give "postgres://" or "postgresql://"; SQLAlchemy needs the driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    return url


meta = MetaData()

leagues = Table(
    "leagues", meta,
    Column("code", String(8), primary_key=True),
    Column("name", String(60), nullable=False),
    Column("scenario", String(16), nullable=False),
    Column("host_hash", String(64), nullable=False),
    Column("closed", Boolean, nullable=False, default=False),
    Column("created", Float, nullable=False),
    Column("expires", Float, nullable=False, index=True),
)

runs = Table(
    "runs", meta,
    Column("id", String(16), primary_key=True),
    Column("token_hash", String(64), nullable=False),
    Column("nickname", String(24), nullable=False),
    Column("scenario", String(16), nullable=False, index=True),
    Column("league_code", String(8), nullable=True, index=True),
    Column("state", Text, nullable=False),
    Column("version", Integer, nullable=False, default=0),      # optimistic locking: no double answers
    Column("phase", String(8), nullable=False, default="design"),
    Column("progress", Integer, nullable=False, default=0),     # questions answered so far (0..17)
    Column("total", Integer, nullable=True, index=True),
    Column("reserve", Integer, nullable=True),
    Column("avg_ms", Integer, nullable=True),
    Column("title", String(40), nullable=True),
    Column("style", String(40), nullable=True),
    Column("finished", Boolean, nullable=False, default=False),
    Column("hidden", Boolean, nullable=False, default=False),
    Column("created", Float, nullable=False, index=True),
    Column("finished_at", Float, nullable=True),
)

LEAGUE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O or 1/I mix-ups


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_matches(token: Optional[str], stored_hash: str) -> bool:
    if not token:
        return False
    return hmac.compare_digest(hash_token(token), stored_hash)


class Conflict(Exception):
    """Two requests tried to change the same run at the same time."""


class Store:
    def __init__(self, url: Optional[str] = None):
        self.url = url or database_url()
        kw = {"pool_pre_ping": True, "future": True}
        if self.url.startswith("sqlite"):
            kw["connect_args"] = {"check_same_thread": False}
        else:
            # Neon closes idle connections and scales to zero; recycle them well before that.
            kw.update(pool_recycle=240, pool_size=5, max_overflow=5)
        self.engine: Engine = create_engine(self.url, **kw)
        meta.create_all(self.engine)
        self._last_cleanup = 0.0
        if not self.persistent:
            log.warning("DATABASE_URL is not set: ranked scores are stored on Render's temporary disk and WILL BE LOST "
                        "on the next restart. Add a Postgres DATABASE_URL (see GUIDE.md, step 6).")

    @property
    def kind(self) -> str:
        return "postgres" if self.url.startswith("postgresql") else "sqlite"

    @property
    def persistent(self) -> bool:
        """False on Render without DATABASE_URL: Render's disk is wiped on every restart, deploy and spin-down."""
        return not (self.kind == "sqlite" and os.getenv("RENDER"))

    # ------------------------------------------------------------- runs
    def create_run(self, nickname: str, scenario: str, league_code: Optional[str], state: dict) -> tuple[str, str]:
        run_id, token = secrets.token_hex(8), secrets.token_urlsafe(24)
        with self.engine.begin() as c:
            c.execute(insert(runs).values(id=run_id, token_hash=hash_token(token), nickname=nickname, scenario=scenario,
                                          league_code=league_code, state=json.dumps(state), version=0, phase="design",
                                          progress=0, finished=False, hidden=False, created=time.time()))
        self.maybe_cleanup()
        return run_id, token

    def get_run(self, run_id: str) -> Optional[dict]:
        with self.engine.connect() as c:
            row = c.execute(select(runs).where(runs.c.id == run_id)).mappings().first()
        if not row:
            return None
        out = dict(row)
        out["state"] = json.loads(out["state"])
        return out

    def save_run(self, row: dict, state: dict) -> None:
        """Write the new state, but only if nobody else changed the run in the meantime."""
        res = state.get("result") or {}
        cog = res.get("cognition") or {}
        values = {"state": json.dumps(state), "version": row["version"] + 1, "phase": state["phase"],
                  "progress": len(state["answers"])}
        if state["phase"] == "done":
            values.update(finished=True, finished_at=time.time(), total=res.get("total"), reserve=res.get("reserve"),
                          avg_ms=int((cog.get("avgSeconds") or 25) * 1000), title=res.get("title"), style=cog.get("style"))
        with self.engine.begin() as c:
            n = c.execute(update(runs).where(and_(runs.c.id == row["id"], runs.c.version == row["version"]))
                          .values(**values)).rowcount
        if n != 1:
            raise Conflict()

    def hide_run(self, run_id: str, league_code: Optional[str] = None) -> bool:
        cond = runs.c.id == run_id
        if league_code:
            cond = and_(cond, runs.c.league_code == league_code)
        with self.engine.begin() as c:
            return c.execute(update(runs).where(cond).values(hidden=True)).rowcount == 1

    def delete_run(self, run_id: str) -> bool:
        with self.engine.begin() as c:
            return c.execute(delete(runs).where(runs.c.id == run_id)).rowcount == 1

    # ------------------------------------------------------------- rankings
    _ORDER = (runs.c.total.desc(), runs.c.reserve.desc(), runs.c.avg_ms.asc(), runs.c.finished_at.asc())

    @staticmethod
    def _rank_rows(rows) -> list[dict]:
        return [{"rank": i + 1, "runId": r["id"], "nickname": r["nickname"], "total": r["total"], "credits": r["reserve"],
                 "avgSeconds": round((r["avg_ms"] or 0) / 1000, 1), "title": r["title"], "style": r["style"]}
                for i, r in enumerate(rows)]

    def leaderboard(self, scenario: str, limit: int = 20, since_days: Optional[float] = None) -> list[dict]:
        cond = and_(runs.c.scenario == scenario, runs.c.finished.is_(True), runs.c.hidden.is_(False))
        if since_days:
            cond = and_(cond, runs.c.finished_at >= time.time() - since_days * 86400)
        with self.engine.connect() as c:
            rows = c.execute(select(runs.c.id, runs.c.nickname, runs.c.total, runs.c.reserve, runs.c.avg_ms, runs.c.title,
                                    runs.c.style).where(cond).order_by(*self._ORDER).limit(limit)).mappings().all()
        return self._rank_rows(rows)

    def rank_of(self, row: dict) -> dict:
        """Where a finished run stands: in its league (if any) and in the all-time hall of fame."""
        out = {}
        with self.engine.connect() as c:
            def better(extra):
                cond = and_(runs.c.scenario == row["scenario"], runs.c.finished.is_(True), runs.c.hidden.is_(False), extra)
                beats = (runs.c.total > row["total"]) | and_(runs.c.total == row["total"], runs.c.reserve > row["reserve"]) | \
                        and_(runs.c.total == row["total"], runs.c.reserve == row["reserve"], runs.c.avg_ms < row["avg_ms"])
                n = c.execute(select(func.count()).select_from(runs).where(and_(cond, beats))).scalar_one()
                total = c.execute(select(func.count()).select_from(runs).where(cond)).scalar_one()
                return {"rank": n + 1, "of": total}
            out["global"] = better(runs.c.id.isnot(None))
            if row["league_code"]:
                out["league"] = better(runs.c.league_code == row["league_code"])
        return out

    # ------------------------------------------------------------- leagues
    def create_league(self, name: str, scenario: str) -> tuple[str, str]:
        token = secrets.token_urlsafe(24)
        now = time.time()
        with self.engine.begin() as c:
            for _ in range(20):
                code = "".join(secrets.choice(LEAGUE_ALPHABET) for _ in range(5))
                if not c.execute(select(leagues.c.code).where(leagues.c.code == code)).first():
                    break
            c.execute(insert(leagues).values(code=code, name=name, scenario=scenario, host_hash=hash_token(token),
                                             closed=False, created=now, expires=now + LEAGUE_HOURS * 3600))
        self.maybe_cleanup()
        return code, token

    def get_league(self, code: str) -> Optional[dict]:
        with self.engine.connect() as c:
            row = c.execute(select(leagues).where(leagues.c.code == code)).mappings().first()
        if not row or row["expires"] < time.time():
            return None
        return dict(row)

    def close_league(self, code: str) -> None:
        with self.engine.begin() as c:
            c.execute(update(leagues).where(leagues.c.code == code).values(closed=True))

    def league_board(self, code: str) -> dict:
        with self.engine.connect() as c:
            done = c.execute(select(runs.c.id, runs.c.nickname, runs.c.total, runs.c.reserve, runs.c.avg_ms, runs.c.title,
                                    runs.c.style).where(and_(runs.c.league_code == code, runs.c.finished.is_(True),
                                                             runs.c.hidden.is_(False))).order_by(*self._ORDER).limit(100)).mappings().all()
            playing = c.execute(select(runs.c.id, runs.c.nickname, runs.c.progress).where(
                and_(runs.c.league_code == code, runs.c.finished.is_(False), runs.c.hidden.is_(False),
                     runs.c.created >= time.time() - 3 * 3600)).order_by(runs.c.created).limit(200)).mappings().all()
        return {"ranking": self._rank_rows(done),
                "playing": [{"runId": p["id"], "nickname": p["nickname"], "progress": p["progress"]} for p in playing]}

    # ------------------------------------------------------------- retention
    def maybe_cleanup(self, force: bool = False) -> int:
        """Delete old runs and expired leagues (at most once an hour)."""
        now = time.time()
        if not force and now - self._last_cleanup < 3600:
            return 0
        self._last_cleanup = now
        with self.engine.begin() as c:
            n = c.execute(delete(runs).where(runs.c.created < now - RETENTION_DAYS * 86400)).rowcount
            c.execute(delete(leagues).where(leagues.c.expires < now - 86400))
        return n

    def ping(self) -> bool:
        with self.engine.connect() as c:
            return c.execute(select(1)).scalar_one() == 1
