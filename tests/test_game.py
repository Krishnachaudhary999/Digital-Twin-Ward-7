import time

import pytest
from fastapi.testclient import TestClient

from app import game
from app.main import app, manager


@pytest.fixture()
def client():
    manager.rooms.clear()
    return TestClient(app)


def make_room(client):
    r = client.post("/api/rooms").json()
    return r["code"], {"X-Host-Token": r["hostToken"]}


def test_health_and_static(client):
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/").status_code == 200
    assert client.get("/questions.json").json()["questions"]
    ward = client.get("/ward7.html")
    assert ward.status_code == 200 and "Digital Twin Ward 7" in ward.text
    sim = client.get("/simulator.html")
    assert sim.status_code == 200 and "Twin Architect" in sim.text


def test_full_quick_game(client):
    code, host = make_room(client)
    a = client.post(f"/api/rooms/{code}/join", json={"name": "Aino"}).json()["pid"]
    b = client.post(f"/api/rooms/{code.lower()}/join", json={"name": "  Mikko  "}).json()["pid"]
    s = client.post(f"/api/rooms/{code}/control", json={"action": "start", "quick": True}, headers=host).json()
    assert s["phase"] == "question" and s["total"] == 6
    questions = {q["id"]: q for q in client.get("/questions.json").json()["questions"]}
    for _ in range(s["total"]):
        st = client.get(f"/api/rooms/{code}/state", params={"pid": a}).json()
        q = questions[st["qid"]]
        if q["type"] == "split":
            client.post(f"/api/rooms/{code}/answer", json={"pid": a, "split": [50, 50, 0, 0]})
            client.post(f"/api/rooms/{code}/answer", json={"pid": b, "split": [1, 1, 1, 1]})
        else:
            right = q["answer"] if q["answer"] is not None else 0
            client.post(f"/api/rooms/{code}/answer", json={"pid": a, "choice": right})
            client.post(f"/api/rooms/{code}/answer", json={"pid": b, "choice": (right + 1) % 4})
        rev = client.post(f"/api/rooms/{code}/control", json={"action": "reveal"}, headers=host).json()
        assert rev["results"]["count"] == 2
        if q["type"] == "split":
            assert rev["results"]["average"] == [37.5, 37.5, 12.5, 12.5]
        client.post(f"/api/rooms/{code}/control", json={"action": "next"}, headers=host)
    end = client.get(f"/api/rooms/{code}/state", params={"pid": a}).json()
    assert end["phase"] == "end"
    assert end["you"]["rank"] == 1 and end["leaderboard"][0]["name"] == "Aino"
    assert end["leaderboard"][1]["name"] == "Mikko"
    assert len(end["report"]) == 6
    assert any(r["correctPct"] == 50 for r in end["report"])


def test_security_and_validation(client):
    code, host = make_room(client)
    pid = client.post(f"/api/rooms/{code}/join", json={"name": "P"}).json()["pid"]
    # players cannot control the game
    assert client.post(f"/api/rooms/{code}/control", json={"action": "start"}).status_code == 403
    assert client.post(f"/api/rooms/{code}/control", json={"action": "start"}, headers={"X-Host-Token": "nope"}).status_code == 403
    # answering before start is refused
    assert client.post(f"/api/rooms/{code}/answer", json={"pid": pid, "choice": 0}).status_code == 400
    client.post(f"/api/rooms/{code}/control", json={"action": "start"}, headers=host)
    # invalid choices
    assert client.post(f"/api/rooms/{code}/answer", json={"pid": pid, "choice": 9}).status_code == 400
    assert client.post(f"/api/rooms/{code}/answer", json={"pid": "unknownpid", "choice": 0}).status_code == 404
    # first answer counts, second is ignored
    client.post(f"/api/rooms/{code}/answer", json={"pid": pid, "choice": 3})
    client.post(f"/api/rooms/{code}/answer", json={"pid": pid, "choice": 0})
    st = client.get(f"/api/rooms/{code}/state", params={"pid": pid}).json()
    assert st["you"]["choice"] == 3
    # results are hidden from players until reveal
    assert "results" not in st
    # unknown room
    assert client.get("/api/rooms/ZZZZ/state").status_code == 404
    # empty name refused
    assert client.post(f"/api/rooms/{code}/join", json={"name": "   "}).status_code == 400


def test_speed_bonus_and_split_validation():
    mgr = game.RoomManager([
        {"id": "a", "type": "choice", "quick": True, "options": ["x", "y"], "answer": 1},
        {"id": "b", "type": "split", "quick": True, "options": ["x", "y"], "answer": None},
    ])
    room = mgr.create()
    p = room.join("Tester")
    room.control("start")
    assert room.answer(p, choice=1) >= 140          # fast and correct
    room.control("next")
    with pytest.raises(game.GameError):
        room.answer(p, split=[0, 0])
    with pytest.raises(game.GameError):
        room.answer(p, split=[1])
    assert room.answer(p, split=[3, 1]) == game.POLL_POINTS
    assert room.answers["b"][p].split == [75.0, 25.0]


def test_idle_rooms_are_removed(monkeypatch):
    mgr = game.RoomManager([{"id": "a", "type": "choice", "options": ["x"], "answer": 0}])
    old = mgr.create()
    old.touched = time.time() - game.ROOM_TTL - 1
    mgr.create()
    assert old.code not in mgr.rooms
