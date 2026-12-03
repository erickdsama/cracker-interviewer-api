import random

from app.db import SessionLocal
from app.exercises import pick_exercise, starter_code, sync_bank
from app.models import CompanyProfile, Exercise
from conftest import signup

CLIENT = "client-aaaaaaaa"


def coding_session(client, auth, process, step_type="coding"):
    st = client.post(f"/v1/processes/{process['id']}/steps", json={"type": step_type, "duration_min": 30}, headers=auth).json()
    r = client.post(f"/v1/steps/{st['id']}/sessions", headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def test_coding_session_gets_exercise_and_runs(client, auth, process):
    s = coding_session(client, auth, process)
    assert s["workspace"] == "editor" and s["exercise_id"]

    ex = client.get(f"/v1/sessions/{s['id']}/exercise", headers=auth).json()
    assert ex["kind"] == "coding" and ex["statement"] and set(ex["starter"]) == {"python", "javascript", "typescript", "java", "go"}
    assert "reference" not in ex and ex["hidden_tests"] > 0
    assert all("hidden" not in e for e in ex["examples"])

    r = client.put(f"/v1/sessions/{s['id']}/workspace", json={"client_id": CLIENT, "language": "python", "code": "x = 1"}, headers=auth)
    assert r.status_code == 200 and r.json()["code"] == "x = 1"

    fail = client.post(f"/v1/sessions/{s['id']}/run", json={"client_id": CLIENT, "language": "python", "code": "nope"}, headers=auth).json()
    assert fail["status"] == "failed" and fail["passed"] == 0
    hidden = [t for t in fail["tests"] if t["hidden"]]
    assert hidden and all(t["args"] is None and t["expected"] is None and t["got"] is None for t in hidden)
    visible = [t for t in fail["tests"] if not t["hidden"]]
    assert visible and visible[0]["args"] is not None

    ok = client.post(f"/v1/sessions/{s['id']}/run", json={"client_id": CLIENT, "language": "go", "code": "// PASS"}, headers=auth).json()
    assert ok["status"] == "passed" and ok["passed"] == ok["total"]

    ws = client.get(f"/v1/sessions/{s['id']}/workspace", headers=auth).json()
    assert ws["runs"] == 2 and ws["language"] == "go" and ws["last_run"]["status"] == "passed"


def test_run_limit_and_ownership(client, auth, process, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_runs_per_session", 1)
    s = coding_session(client, auth, process)
    body = {"client_id": CLIENT, "language": "python", "code": "PASS"}
    assert client.post(f"/v1/sessions/{s['id']}/run", json=body, headers=auth).status_code == 200
    r = client.post(f"/v1/sessions/{s['id']}/run", json=body, headers=auth)
    assert r.status_code == 429

    other = signup(client)
    assert client.get(f"/v1/sessions/{s['id']}/exercise", headers=other).status_code == 404
    assert client.post(f"/v1/sessions/{s['id']}/run", json=body, headers=other).status_code == 404


def test_system_design_gets_board_and_cannot_run(client, auth, process):
    s = coding_session(client, auth, process, "system_design")
    assert s["workspace"] == "board"
    ex = client.get(f"/v1/sessions/{s['id']}/exercise", headers=auth).json()
    assert ex["kind"] == "system_design" and ex["starter"] == {}
    r = client.put(
        f"/v1/sessions/{s['id']}/workspace",
        json={"client_id": CLIENT, "board": {"elements": []}, "board_text": "LB -> API -> DB"},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["board"] == {"elements": []}
    r = client.post(f"/v1/sessions/{s['id']}/run", json={"client_id": CLIENT, "language": "python", "code": "PASS"}, headers=auth)
    assert r.status_code == 409


def test_behavioral_has_no_exercise(client, auth, process):
    s = coding_session(client, auth, process, "behavioral")
    assert s["workspace"] is None and s["exercise_id"] is None
    assert client.get(f"/v1/sessions/{s['id']}/exercise", headers=auth).status_code == 404


def test_pick_respects_level_and_company_topics(client):
    with SessionLocal() as db:
        sync_bank(db)
        db.add(CompanyProfile(key="acme", name="Acme", topics={"Graph": 1.0}, difficulty={"easy": 0, "medium": 1, "hard": 0}, source="test"))
        db.commit()
        rng = random.Random(7)
        juniors = {pick_exercise(db, step_type="coding", level="junior", company=None, process_id=None, rng=rng).difficulty for _ in range(60)}
        assert "hard" not in juniors
        picks = [pick_exercise(db, step_type="coding", level="mid", company="ACME", process_id=None, rng=rng) for _ in range(60)]
        assert sum("Graph" in e.topics for e in picks) > 30


def test_starter_code_types():
    sig = {"name": "groupWords", "params": [{"name": "words", "type": "string[]"}, {"name": "k", "type": "int"}], "returns": "string[][]"}
    code = starter_code(sig)
    assert "def group_words(words: list[str], k: int) -> list[list[str]]:" in code["python"]
    assert "func groupWords(words []string, k int) [][]string" in code["go"]
    assert "public String[][] groupWords(String[] words, int k)" in code["java"]
