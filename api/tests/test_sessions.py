import pytest

from app import queue
from conftest import signup

CLIENT = "client-aaaaaaaa"
OTHER = "client-bbbbbbbb"


@pytest.fixture
def step(client, auth, process):
    r = client.post(
        f"/v1/processes/{process['id']}/steps", json={"type": "behavioral", "duration_min": 15}, headers=auth
    )
    return r.json()


def new_session(client, auth, step):
    r = client.post(f"/v1/steps/{step['id']}/sessions", headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def start(client, auth, sid, cid=CLIENT, **kw):
    return client.post(f"/v1/sessions/{sid}/start", json={"client_id": cid, **kw}, headers=auth)


def test_full_lifecycle(client, auth, step):
    s = new_session(client, auth, step)
    # Unfinished attempt is reused instead of duplicated.
    assert new_session(client, auth, step)["id"] == s["id"]
    r = start(client, auth, s["id"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["session"]["status"] == "connecting"
    assert body["credential"]["provider"] == "fake" and body["credential"]["script"]
    assert body["segment"] == 1
    assert client.get("/v1/me/minutes", headers=auth).json()["reserved"] == 15

    assert client.post(f"/v1/sessions/{s['id']}/connected", json={"client_id": CLIENT}, headers=auth).json()["status"] == "live"
    r = client.post(
        f"/v1/sessions/{s['id']}/events",
        json={"client_id": CLIENT, "events": [{"type": "interviewer_turn", "t_ms": 500, "payload": {"text": "Cuéntame de un conflicto"}}]},
        headers=auth,
    )
    assert r.status_code == 204
    r = client.put(
        f"/v1/sessions/{s['id']}/audio?segment=1&seq=0&segment_start_ms=0",
        content=b"\x1aE\xdf\xa3fakewebm",
        headers={**auth, "Content-Type": "audio/webm;codecs=opus"},
    )
    assert r.status_code == 204
    hb = client.post(f"/v1/sessions/{s['id']}/heartbeat", json={"client_id": CLIENT}, headers=auth).json()
    assert hb["status"] == "live" and not hb["should_finish"]

    # Pause and resume: new segment, interviewer turns go into the resume prompt.
    assert client.post(f"/v1/sessions/{s['id']}/pause", json={"client_id": CLIENT, "reason": "user"}, headers=auth).json()["status"] == "paused"
    r = start(client, auth, s["id"])
    assert r.json()["segment"] == 2

    fin = client.post(f"/v1/sessions/{s['id']}/finish", json={"client_id": CLIENT}, headers=auth).json()
    assert fin["status"] == "evaluating"
    assert queue.memory_jobs[-1] == {"kind": "evaluate_session", "session_id": s["id"]}
    m = client.get("/v1/me/minutes", headers=auth).json()
    assert m["reserved"] == 0 and m["used"] >= 0
    ev = client.get(f"/v1/sessions/{s['id']}/evaluation", headers=auth).json()
    assert ev["status"] == "pending"
    # Finishing twice is harmless.
    again = client.post(f"/v1/sessions/{s['id']}/finish", json={"client_id": CLIENT}, headers=auth)
    assert again.status_code == 200 and again.json()["status"] == "evaluating"


def test_consent_required(client, process):
    h = signup(client, consent=False)
    p = client.post("/v1/processes", json={"role": "x"}, headers=h).json()
    st = client.post(f"/v1/processes/{p['id']}/steps", json={"type": "screening"}, headers=h).json()
    s = client.post(f"/v1/steps/{st['id']}/sessions", headers=h).json()
    r = start(client, h, s["id"])
    assert r.status_code == 412 and r.json()["detail"]["code"] == "consent_required"


def test_quota_blocks_start_and_failed_connect_releases_it(client, auth, process):
    # Quota is 40 min in tests: a 30 min session fits once, a second 30 min one does not.
    a = client.post(f"/v1/processes/{process['id']}/steps", json={"type": "coding", "duration_min": 30}, headers=auth).json()
    b = client.post(f"/v1/processes/{process['id']}/steps", json={"type": "system_design", "duration_min": 30}, headers=auth).json()
    sa, sb = new_session(client, auth, a), new_session(client, auth, b)
    assert start(client, auth, sa["id"]).status_code == 200
    r = start(client, auth, sb["id"])
    assert r.status_code == 402 and r.json()["detail"]["code"] == "quota_exhausted"
    # First connection fails: minutes come back and the session returns to ready.
    r = client.post(f"/v1/sessions/{sa['id']}/connect-failed", json={"client_id": CLIENT}, headers=auth)
    assert r.json()["status"] == "ready"
    assert start(client, auth, sb["id"]).status_code == 200


def test_second_device_needs_take_over(client, auth, step):
    s = new_session(client, auth, step)
    start(client, auth, s["id"])
    client.post(f"/v1/sessions/{s['id']}/connected", json={"client_id": CLIENT}, headers=auth)
    r = start(client, auth, s["id"], cid=OTHER)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "session_open_elsewhere"
    # The other tab cannot pause or finish it either.
    assert client.post(f"/v1/sessions/{s['id']}/pause", json={"client_id": OTHER}, headers=auth).status_code == 409
    r = start(client, auth, s["id"], cid=OTHER, take_over=True)
    assert r.status_code == 200 and r.json()["segment"] == 2
    assert client.post(f"/v1/sessions/{s['id']}/heartbeat", json={"client_id": CLIENT}, headers=auth).status_code == 409


def test_finish_before_start_is_rejected(client, auth, step):
    s = new_session(client, auth, step)
    r = client.post(f"/v1/sessions/{s['id']}/finish", json={"client_id": CLIENT}, headers=auth)
    assert r.status_code == 409


def test_retry_only_after_evaluation_ends(client, auth, step):
    s = new_session(client, auth, step)
    start(client, auth, s["id"])
    client.post(f"/v1/sessions/{s['id']}/connected", json={"client_id": CLIENT}, headers=auth)
    client.post(f"/v1/sessions/{s['id']}/finish", json={"client_id": CLIENT}, headers=auth)
    r = client.post(f"/v1/sessions/{s['id']}/evaluation/retry", headers=auth)
    assert r.status_code == 409  # still evaluating


def test_audio_rejected_after_close(client, auth, step):
    s = new_session(client, auth, step)
    start(client, auth, s["id"])
    client.post(f"/v1/sessions/{s['id']}/connected", json={"client_id": CLIENT}, headers=auth)
    client.post(f"/v1/sessions/{s['id']}/finish", json={"client_id": CLIENT}, headers=auth)
    r = client.put(
        f"/v1/sessions/{s['id']}/audio?segment=1&seq=1&segment_start_ms=0", content=b"x", headers={**auth, "Content-Type": "audio/webm"}
    )
    assert r.status_code == 409


def test_resume_prompt_includes_previous_questions():
    from app.prompts import build_interviewer_prompt

    p = build_interviewer_prompt(
        step_type="behavioral", level="senior", language="en", duration_min=15, jd=None, company="Acme",
        role="SRE", cv="cv", instructions=None, previous_turns=["Q1?", "Q2?"], remaining_min=7,
    )
    assert "Q2?" in p and "about 7 minutes" in p and "Speak only in English" in p
    # Fixed prefix first so the provider can cache it.
    assert p.index("Rules:") < p.index("<job_description>")
