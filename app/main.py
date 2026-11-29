"""Twin on Trial - FastAPI server.

Run locally:   uvicorn app.main:app --reload
Then open:     http://localhost:8000          (live quiz)
               http://localhost:8000/arena.html  (ranked 25-second simulation)
"""
from __future__ import annotations

import hmac
import json
import os
import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import sim_engine as sim
from .db import RETENTION_DAYS, Conflict, Store, token_matches
from .game import GameError, RoomManager
from .security import HSTS, LIMITS, SECURITY_HEADERS, RateLimiter, clean_nickname, client_ip

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
CONTENT = json.loads((STATIC / "questions.json").read_text(encoding="utf-8"))

app = FastAPI(title="Twin on Trial", version="2.0.0",
              description="Live quiz and ranked simulation on the legal issues and ethics of digital twins.")
manager = RoomManager(CONTENT["questions"])
store = Store()
limiter = RateLimiter()
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
Scenario = Literal["health", "city", "factory"]

# Allow a front end hosted elsewhere (for example GitHub Pages) to call this API.
origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"],
                   allow_headers=["Content-Type", "X-Host-Token", "X-Run-Token", "X-Admin-Token"])


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@app.exception_handler(GameError)
async def game_error_handler(_: Request, exc: GameError):
    return JSONResponse({"error": str(exc)}, status_code=exc.status)


@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError):
    return JSONResponse({"error": str(exc)}, status_code=exc.status)


@app.exception_handler(sim.RuleError)
async def rule_error_handler(_: Request, exc: sim.RuleError):
    return JSONResponse({"error": str(exc)}, status_code=400)


@app.exception_handler(Conflict)
async def conflict_handler(_: Request, __: Conflict):
    return JSONResponse({"error": "That answer was already received. Refresh the page."}, status_code=409)


def limit(request: Request, bucket: str) -> None:
    n, window = LIMITS[bucket]
    if not limiter.allow(client_ip(request), bucket, n, window):
        raise ApiError("Too many requests. Please wait a minute and try again.", 429)


# ============================================================== live quiz (rooms in memory)
class JoinBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class AnswerBody(BaseModel):
    pid: str = Field(min_length=4, max_length=64)
    choice: Optional[int] = None
    split: Optional[list[float]] = Field(default=None, max_length=8)


class ControlBody(BaseModel):
    action: Literal["start", "reveal", "leaderboard", "next", "end", "lobby"]
    quick: bool = False


@app.get("/api/health")
def health():
    # Render calls this often. It must NOT touch the database, or a sleeping Neon database would never sleep.
    return {"ok": True, "rooms": len(manager.rooms), "questions": len(manager.questions), "database": store.kind,
            "persistent": store.persistent, "time": time.time()}


@app.get("/api/health/db")
def health_db():
    """Manual check that the database answers (open it once after deploying)."""
    try:
        return {"ok": store.ping(), "database": store.kind}
    except Exception as exc:            # report the type only: never leak connection strings
        return JSONResponse({"ok": False, "database": store.kind, "error": type(exc).__name__}, status_code=503)


@app.post("/api/rooms")
def create_room(request: Request):
    limit(request, "new_room")
    room = manager.create()
    return {"code": room.code, "hostToken": room.host_token}


@app.get("/api/rooms/{code}/state")
def room_state(code: str, pid: Optional[str] = None, x_host_token: Optional[str] = Header(default=None)):
    room = manager.get(code)
    is_host = bool(x_host_token) and hmac.compare_digest(x_host_token, room.host_token)
    return room.snapshot(pid=pid, host=is_host)


@app.post("/api/rooms/{code}/join")
def join_room(code: str, body: JoinBody):
    room = manager.get(code)
    name = clean_nickname(body.name, 20, min_len=1)
    if not name:
        raise GameError("Please enter a nickname.")
    return {"pid": room.join(name), "code": room.code}


@app.post("/api/rooms/{code}/answer")
def answer(code: str, body: AnswerBody):
    room = manager.get(code)
    points = room.answer(body.pid, choice=body.choice, split=body.split)
    return {"ok": True, "points": points if room.phase != "question" else None}


@app.post("/api/rooms/{code}/control")
def control(code: str, body: ControlBody, x_host_token: Optional[str] = Header(default=None)):
    room = manager.get(code)
    manager.check_host(room, x_host_token)
    room.control(body.action, quick=body.quick)
    return room.snapshot(host=True)


# ============================================================== Arena: ranked simulation (stored in the database)
class RunCreate(BaseModel):
    nickname: str = Field(min_length=1, max_length=40)
    scenario: Optional[Scenario] = None
    league: Optional[str] = Field(default=None, max_length=8)


class RunAnswer(BaseModel):
    choice: Optional[str] = Field(default=None, max_length=16)   # null = "I ran out of time"


class LeagueCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scenario: Scenario


class HideBody(BaseModel):
    runId: str = Field(min_length=4, max_length=32)


def load_run(run_id: str, token: Optional[str]) -> dict:
    n, window = LIMITS["run"]
    if not limiter.allow(run_id[:32], "run", n, window):
        raise ApiError("Too many requests for this run. Slow down.", 429)
    row = store.get_run(run_id)
    if not row or not token_matches(token, row["token_hash"]):
        raise ApiError("Run not found.", 404)          # same message either way: don't reveal which runs exist
    return row


def run_view(row: dict) -> dict:
    st = row["state"]
    out = sim.public_view(st) | {"runId": row["id"], "nickname": row["nickname"], "league": row["league_code"],
                                 "now": time.time()}
    if st["awaiting"] == "answer" and st["pending"]:
        out["pending"] = st["pending"] | {"deadline": st["asked_at"] + sim.QUESTION_SECONDS,
                                          "seconds": sim.QUESTION_SECONDS}
    if st["phase"] == "done":
        out["rank"] = store.rank_of(store.get_run(row["id"]))
    return out


@app.get("/api/arena/info")
def arena_info():
    return {"seconds": sim.QUESTION_SECONDS, "grace": sim.GRACE_SECONDS, "budget": sim.BUDGET, "months": sim.MONTHS,
            "retentionDays": RETENTION_DAYS, "incidentMonths": sorted(sim.SCHEDULE), "persistent": store.persistent,
            "designQuestions": len(sim.MODULES), "incidents": len(sim.SCHEDULE), "scoring": sim.SCORING,
            "scenarios": {k: {"name": v["name"], "where": v["where"], "tagline": v["tagline"]} for k, v in sim.SCENARIOS.items()}}


@app.post("/api/arena/runs")
def create_run(body: RunCreate, request: Request):
    limit(request, "new_run")
    nickname = clean_nickname(body.nickname)
    if not nickname:
        raise ApiError("Please choose a nickname with at least 2 letters or digits.")
    league_code, scenario = None, body.scenario
    if body.league:
        league = store.get_league(body.league.strip().upper())
        if not league:
            raise ApiError("League not found. Check the code.", 404)
        if league["closed"]:
            raise ApiError("This league is closed.", 409)
        league_code, scenario = league["code"], league["scenario"]
    if not scenario:
        raise ApiError("Pick a scenario.")
    state = sim.new_state(scenario)
    run_id, token = store.create_run(nickname, scenario, league_code, state)
    return {"runId": run_id, "token": token, "view": run_view(store.get_run(run_id))}


@app.get("/api/arena/runs/{run_id}")
def get_run(run_id: str, x_run_token: Optional[str] = Header(default=None)):
    return run_view(load_run(run_id, x_run_token))


@app.post("/api/arena/runs/{run_id}/reveal")
def reveal(run_id: str, x_run_token: Optional[str] = Header(default=None)):
    """Show the next question. Its 25-second clock starts NOW, on the server."""
    row = load_run(run_id, x_run_token)
    st = row["state"]
    q = sim.reveal(st)
    store.save_run(row, st)
    return {"question": q, "kpis": sim.kpis(st), "log": st["log"][:12], "progress": sim.public_view(st)["progress"]}


@app.post("/api/arena/runs/{run_id}/answer")
def answer_run(run_id: str, body: RunAnswer, x_run_token: Optional[str] = Header(default=None)):
    row = load_run(run_id, x_run_token)
    st = row["state"]
    out = sim.answer(st, body.choice)
    store.save_run(row, st)
    out["log"] = st["log"][:12]
    out["progress"] = sim.public_view(st)["progress"]
    if st["phase"] == "done":
        fresh = store.get_run(run_id)
        out["result"] = st["result"]
        out["rank"] = store.rank_of(fresh)
    return out


@app.delete("/api/arena/runs/{run_id}")
def delete_own_run(run_id: str, x_run_token: Optional[str] = Header(default=None)):
    """Right to erasure: a player can delete their own run at any time."""
    load_run(run_id, x_run_token)
    store.delete_run(run_id)
    return {"ok": True}


@app.get("/api/arena/leaderboard")
def hall_of_fame(scenario: Scenario, days: Optional[float] = None):
    return {"scenario": scenario, "ranking": store.leaderboard(scenario, 20, since_days=days)}


# ---------------------------------------------------------------- leagues (a class competition)
def load_league(code: str) -> dict:
    lg = store.get_league(code.strip().upper())
    if not lg:
        raise ApiError("League not found or expired.", 404)
    return lg


def require_host(lg: dict, token: Optional[str]) -> None:
    if not token_matches(token, lg["host_hash"]):
        raise ApiError("Only the league host can do that.", 403)


@app.post("/api/leagues")
def create_league(body: LeagueCreate, request: Request):
    limit(request, "new_league")
    name = clean_nickname(body.name, 60)
    if not name:
        raise ApiError("Please give the league a name.")
    code, token = store.create_league(name, body.scenario)
    return {"code": code, "hostToken": token}


@app.get("/api/leagues/{code}")
def league_view(code: str):
    lg = load_league(code)
    sc = sim.SCENARIOS[lg["scenario"]]
    return {"code": lg["code"], "name": lg["name"], "scenario": lg["scenario"], "scenarioName": sc["name"],
            "closed": lg["closed"], "expires": lg["expires"], "now": time.time(),
            "totalQuestions": len(sim.MODULES) + len(sim.SCHEDULE), **store.league_board(lg["code"])}


@app.post("/api/leagues/{code}/close")
def close_league(code: str, x_host_token: Optional[str] = Header(default=None)):
    lg = load_league(code)
    require_host(lg, x_host_token)
    store.close_league(lg["code"])
    return league_view(lg["code"])


@app.post("/api/leagues/{code}/hide")
def hide_from_league(code: str, body: HideBody, x_host_token: Optional[str] = Header(default=None)):
    lg = load_league(code)
    require_host(lg, x_host_token)
    if not store.hide_run(body.runId, lg["code"]):
        raise ApiError("Player not found in this league.", 404)
    return league_view(lg["code"])


# ---------------------------------------------------------------- admin (only if ADMIN_TOKEN is set)
@app.delete("/api/admin/runs/{run_id}")
def admin_delete(run_id: str, x_admin_token: Optional[str] = Header(default=None)):
    if not ADMIN_TOKEN:
        raise ApiError("Not found.", 404)
    if not x_admin_token or not hmac.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise ApiError("Forbidden.", 403)
    return {"deleted": store.delete_run(run_id)}


# ============================================================== middleware and static files
@app.middleware("http")
async def security_layer(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method != "OPTIONS":
        n, window = LIMITS["api"]
        if not limiter.allow(client_ip(request), "api", n, window):
            return JSONResponse({"error": "Too many requests. Please slow down."}, status_code=429)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    for k, v in SECURITY_HEADERS.items():
        if k == "Content-Security-Policy" and request.url.path in ("/docs", "/redoc"):
            continue                      # FastAPI's API docs load their scripts from a CDN
        response.headers.setdefault(k, v)
    if request.headers.get("x-forwarded-proto") == "https":
        response.headers["Strict-Transport-Security"] = HSTS
    return response


# The front end (index.html, arena.html, ...) is served from the same server.
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
