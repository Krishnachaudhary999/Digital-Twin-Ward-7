"""Tests for the ranked Arena: engine rules, the 25-second clock, storage, leagues and security."""
import json

import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import main
from app import sim_engine as E
from app.security import RateLimiter, clean_nickname

T0 = 1_800_000_000.0
GOOD = {"fault": "pause", "explain": "explain", "reuse": "refuse", "bias": "retrain", "attack": "report",
        "update": "test", "audit": "coop", "exit": "respect"}
DESIGN = ["min", "dpia", "advise", "explain", "logs", "trained", "basic", "no", "std"]


# ------------------------------------------------------------------ engine
def play_engine(scenario="health", design=DESIGN, delay=3.0, timeouts=()):
    s, t = E.new_state(scenario), T0
    i = 0
    while s["phase"] != "done":
        q = E.reveal(s, now=t)
        if i in timeouts:
            E.answer(s, None, now=t + 30)
        elif q["type"] == "design":
            E.answer(s, design[q["index"]], now=t + delay)
        else:
            ids = [c["id"] for c in q["choices"]]
            E.answer(s, GOOD[q["key"]] if GOOD[q["key"]] in ids else ids[0], now=t + delay)
        t += 60
        i += 1
    return s


def test_run_has_9_design_questions_and_8_incidents():
    s = play_engine()
    kinds = [a["kind"] for a in s["answers"]]
    assert kinds.count("design") == 9 and kinds.count("incident") == 8
    json.dumps(s)                                        # the whole state can be stored as JSON


def test_score_breakdown_adds_up_and_good_play_wins():
    good = play_engine()["result"]
    b = good["breakdown"]
    assert good["total"] == max(0, sum(b.values()))
    assert good["title"] == "Responsible Twin Architect"
    reckless = play_engine(design=["all", "tnc", "act", "black", "none", "rubber", "basic", "no", "std"])["result"]
    assert good["total"] > reckless["total"] + 100


def test_25_second_limit_with_grace():
    s = E.new_state("city")
    q = E.reveal(s, now=T0)
    assert q["deadline"] - T0 == 25 == E.QUESTION_SECONDS
    assert E.answer(s, "min", now=T0 + 26.4)["timedOut"] is False      # inside the 1.5 s network grace
    E.reveal(s, now=T0 + 100)
    r = E.answer(s, "consent", now=T0 + 127)                            # too late: a choice is ignored
    assert r["timedOut"] is True and r["picked"] == "tnc"               # the cheapest option is forced


def test_timeouts_cost_points():
    clean = play_engine()["result"]
    slow = play_engine(timeouts={0, 12})["result"]                      # one design + one incident timeout
    assert slow["breakdown"]["timeouts"] == -(E.SCORING["timeout_design"] + E.SCORING["timeout_incident"])
    assert slow["cognition"]["timeouts"] == 2
    assert slow["total"] < clean["total"]


def test_speed_bonus_only_for_good_outcomes_and_faster_is_better():
    fast = play_engine(delay=2)["result"]["breakdown"]["speed"]
    slow = play_engine(delay=20)["result"]["breakdown"]["speed"]
    assert fast > slow >= 0
    assert fast <= E.SCORING["speed_max"] * 8


def test_unaffordable_option_rejected_and_answer_needs_open_question():
    s = E.new_state("factory")
    with pytest.raises(E.RuleError):
        E.answer(s, "min", now=T0)                                       # nothing revealed yet
    E.reveal(s, now=T0)
    with pytest.raises(E.RuleError):
        E.answer(s, "nonsense", now=T0 + 1)
    for mid in ["all", "dpia", "act", "open", "logs", "trained"]:       # spend 20+14+10+14+8+10 = 76 > budget
        q = E.reveal(s, now=T0)
        opt = next(o for o in q["options"] if o["id"] == mid)
        if not opt["affordable"]:
            with pytest.raises(E.RuleError):
                E.answer(s, mid, now=T0 + 1)
            return
        E.answer(s, mid, now=T0 + 1)
    pytest.fail("an over-budget option should have been blocked")


def test_reveal_twice_returns_same_question_and_keeps_clock():
    s = E.new_state("health")
    a = E.reveal(s, now=T0)
    b = E.reveal(s, now=T0 + 10)                    # reloading the page must not reset the clock
    assert a["q"] == b["q"] and b["deadline"] == T0 + 25


def test_cognition_profile_fields():
    cog = play_engine()["result"]["cognition"]
    for k in ["avgSeconds", "fastest", "slowest", "timeouts", "impulsive", "riskTaking", "consistency", "underPressure", "style", "note"]:
        assert k in cog
    assert "not a validated psychological test" in cog["note"]


# ------------------------------------------------------------------ API, storage and security
@pytest.fixture()
def client():
    return TestClient(main.app)


@pytest.fixture()
def clock(monkeypatch):
    now = {"t": T0}
    monkeypatch.setattr(E.time, "time", lambda: now["t"])
    return now


def api_play(client, clock, nickname="Ada", scenario="health", league=None, delay=3.0):
    r = client.post("/api/arena/runs", json={"nickname": nickname, "scenario": scenario, "league": league})
    assert r.status_code == 200, r.text
    rid, h = r.json()["runId"], {"X-Run-Token": r.json()["token"]}
    last = None
    for _ in range(17):
        q = client.post(f"/api/arena/runs/{rid}/reveal", headers=h).json()["question"]
        clock["t"] += delay
        if q["type"] == "design":
            choice = DESIGN[q["index"]]
        else:
            ids = [c["id"] for c in q["choices"]]
            choice = GOOD[q["key"]] if GOOD[q["key"]] in ids else ids[0]
        last = client.post(f"/api/arena/runs/{rid}/answer", headers=h, json={"choice": choice})
        assert last.status_code == 200, last.text
        clock["t"] += 10
    return rid, h, last.json()


def test_full_ranked_run_over_http(client, clock):
    rid, h, last = api_play(client, clock)
    assert last["next"] == "done" and last["result"]["total"] > 0
    assert last["rank"]["global"]["rank"] >= 1
    view = client.get(f"/api/arena/runs/{rid}", headers=h).json()
    assert view["phase"] == "done" and view["result"]["total"] == last["result"]["total"]


def test_wrong_token_and_double_answer(client, clock):
    r = client.post("/api/arena/runs", json={"nickname": "Bob", "scenario": "city"}).json()
    rid, h = r["runId"], {"X-Run-Token": r["token"]}
    assert client.get(f"/api/arena/runs/{rid}", headers={"X-Run-Token": "guess"}).status_code == 404
    assert client.get(f"/api/arena/runs/{rid}").status_code == 404
    client.post(f"/api/arena/runs/{rid}/reveal", headers=h)
    assert client.post(f"/api/arena/runs/{rid}/answer", headers=h, json={"choice": "min"}).status_code == 200
    assert client.post(f"/api/arena/runs/{rid}/answer", headers=h, json={"choice": "min"}).status_code == 400


def test_late_answer_over_http_is_a_timeout(client, clock):
    r = client.post("/api/arena/runs", json={"nickname": "Late", "scenario": "city"}).json()
    rid, h = r["runId"], {"X-Run-Token": r["token"]}
    client.post(f"/api/arena/runs/{rid}/reveal", headers=h)
    clock["t"] += 40
    out = client.post(f"/api/arena/runs/{rid}/answer", headers=h, json={"choice": "all"}).json()
    assert out["timedOut"] is True and out["picked"] == "min"


def test_run_survives_a_server_restart(client, clock):
    r = client.post("/api/arena/runs", json={"nickname": "Persist", "scenario": "factory"}).json()
    rid, h = r["runId"], {"X-Run-Token": r["token"]}
    client.post(f"/api/arena/runs/{rid}/reveal", headers=h)
    client.post(f"/api/arena/runs/{rid}/answer", headers=h, json={"choice": "broad"})
    fresh = dbmod.Store()                                   # a new process would open the same database
    row = fresh.get_run(rid)
    assert row["state"]["design"] == {"data": "broad"} and row["progress"] == 1
    assert dbmod.token_matches(r["token"], row["token_hash"]) and row["token_hash"] != r["token"]


def test_league_ranking_tie_break_hide_and_close(client, clock):
    lg = client.post("/api/leagues", json={"name": "Group B", "scenario": "health"}).json()
    code, host = lg["code"], {"X-Host-Token": lg["hostToken"]}
    a, _, ra = api_play(client, clock, "Aino", league=code.lower(), delay=2)
    b, _, rb = api_play(client, clock, "Mikko", league=code, delay=12)       # same choices, slower
    board = client.get(f"/api/leagues/{code}").json()
    assert [x["nickname"] for x in board["ranking"]][:2] == ["Aino", "Mikko"]
    assert ra["result"]["total"] >= rb["result"]["total"]
    assert client.post(f"/api/leagues/{code}/hide", json={"runId": b}).status_code == 403
    board = client.post(f"/api/leagues/{code}/hide", json={"runId": b}, headers=host).json()
    assert [x["nickname"] for x in board["ranking"]] == ["Aino"]
    assert client.post(f"/api/leagues/{code}/close", headers={"X-Host-Token": "nope"}).status_code == 403
    assert client.post(f"/api/leagues/{code}/close", headers=host).json()["closed"] is True
    late = client.post("/api/arena/runs", json={"nickname": "Late", "league": code})
    assert late.status_code == 409


def test_league_forces_its_scenario(client, clock):
    lg = client.post("/api/leagues", json={"name": "Fair", "scenario": "factory"}).json()
    r = client.post("/api/arena/runs", json={"nickname": "Sam", "scenario": "health", "league": lg["code"]}).json()
    assert r["view"]["scenario"] == "factory"


def test_player_can_delete_own_run(client, clock):
    r = client.post("/api/arena/runs", json={"nickname": "Erase", "scenario": "city"}).json()
    rid, h = r["runId"], {"X-Run-Token": r["token"]}
    assert client.delete(f"/api/arena/runs/{rid}", headers={"X-Run-Token": "x"}).status_code == 404
    assert client.delete(f"/api/arena/runs/{rid}", headers=h).json()["ok"] is True
    assert client.get(f"/api/arena/runs/{rid}", headers=h).status_code == 404


def test_admin_endpoint_disabled_without_token(client):
    assert client.delete("/api/admin/runs/abc", headers={"X-Admin-Token": ""}).status_code == 404


def test_nicknames_are_cleaned():
    assert clean_nickname("  Ada​ <script>x</script> ") == "Ada scriptxscript"
    assert clean_nickname("\x00\x07") is None
    assert len(clean_nickname("A" * 80)) == 24
    assert clean_nickname("Åsa-Liisa") == "Åsa-Liisa"


def test_security_headers_and_health_does_not_need_db(client, monkeypatch):
    r = client.get("/api/health")
    assert r.json()["ok"] is True
    for k in ["Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"]:
        assert k in r.headers
    assert r.headers["Cache-Control"] == "no-store"
    assert "Strict-Transport-Security" in client.get("/api/health", headers={"X-Forwarded-Proto": "https"}).headers
    monkeypatch.setattr(main.store, "ping", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert client.get("/api/health").status_code == 200
    bad = client.get("/api/health/db")
    assert bad.status_code == 503 and "db down" not in bad.text


def test_rate_limiter():
    rl = RateLimiter()
    assert all(rl.allow("1.2.3.4", "x", 3, 60) for _ in range(3))
    assert rl.allow("1.2.3.4", "x", 3, 60) is False
    assert rl.allow("5.6.7.8", "x", 3, 60) is True


def test_database_url_rewrite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db?sslmode=require")
    assert dbmod.database_url() == "postgresql+psycopg://u:p@host/db?sslmode=require"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@host/db")
    assert dbmod.database_url().startswith("postgresql+psycopg://")


def test_quiz_rejects_answers_after_25_seconds(client, monkeypatch):
    from app import game
    r = client.post("/api/rooms").json()
    code, host = r["code"], {"X-Host-Token": r["hostToken"]}
    pid = client.post(f"/api/rooms/{code}/join", json={"name": "Quizzer"}).json()["pid"]
    client.post(f"/api/rooms/{code}/control", json={"action": "start", "quick": True}, headers=host)
    real = game.time.time
    monkeypatch.setattr(game.time, "time", lambda: real() + 30)
    res = client.post(f"/api/rooms/{code}/answer", json={"pid": pid, "choice": 0})
    assert res.status_code == 409 and "Time is up" in res.json()["error"]
    assert game.TIME_LIMIT == 25


def test_api_docs_still_load(client):
    r = client.get("/docs")
    assert r.status_code == 200 and "Content-Security-Policy" not in r.headers
    assert "Content-Security-Policy" in client.get("/arena.html").headers
