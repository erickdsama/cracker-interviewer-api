from conftest import signup


def test_signup_login_and_duplicate(client):
    signup(client, "a@example.com")
    r = client.post("/v1/auth/signup", json={"email": "A@example.com", "password": "password123"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "email_taken"
    assert client.post("/v1/auth/login", json={"email": "a@example.com", "password": "nope-nope"}).status_code == 401
    assert client.post("/v1/auth/login", json={"email": "A@EXAMPLE.com", "password": "password123"}).status_code == 200


def test_unauthenticated(client):
    assert client.get("/v1/processes").status_code == 401


def test_process_name_default_and_dedupe(client, auth):
    a = client.post("/v1/processes", json={"company": "Acme", "role": "Backend"}, headers=auth).json()
    b = client.post("/v1/processes", json={"company": "Acme", "role": "Backend"}, headers=auth).json()
    assert a["name"] == "Backend · Acme"
    assert b["name"] == "Backend · Acme (2)"
    assert a["limited_context"] is True


def test_other_users_cannot_see_process(client, auth, process):
    other = signup(client)
    assert client.get(f"/v1/processes/{process['id']}", headers=other).status_code == 404


def test_cv_upload_txt_and_rejections(client, auth, process):
    pid = process["id"]
    r = client.post(
        f"/v1/processes/{pid}/cv", files={"file": ("cv.txt", b"Erick\nBackend engineer", "text/plain")}, headers=auth
    )
    assert r.status_code == 201 and r.json()["chars"] > 0 and r.json()["scanned"] is False
    r = client.post(f"/v1/processes/{pid}/cv", files={"file": ("cv.exe", b"MZ\x00\x01", "application/octet-stream")}, headers=auth)
    assert r.status_code == 415
    r = client.post(f"/v1/processes/{pid}/cv", files={"file": ("cv.txt", b"", "text/plain")}, headers=auth)
    assert r.status_code == 422
    # A second upload becomes the active one.
    client.post(f"/v1/processes/{pid}/cv", files={"file": ("cv2.txt", b"Second", "text/plain")}, headers=auth)
    cvs = client.get(f"/v1/processes/{pid}/cv", headers=auth).json()
    assert [c["is_active"] for c in cvs] == [True, False]


def test_presets_toggle_without_deleting(client, auth, process):
    pid = process["id"]
    full = client.post(f"/v1/processes/{pid}/steps/preset", json={"preset": "full"}, headers=auth).json()
    assert [s["type"] for s in full if s["enabled"]] == ["screening", "behavioral", "coding", "system_design"]
    tech = client.post(f"/v1/processes/{pid}/steps/preset", json={"preset": "technical_only"}, headers=auth).json()
    enabled = [s["type"] for s in tech if s["enabled"]]
    assert enabled == ["coding", "system_design", "technical_discussion"]
    assert {s["type"] for s in tech} >= {"screening", "behavioral"}  # kept, just disabled


def test_activate_requires_steps(client, auth, process):
    r = client.patch(f"/v1/processes/{process['id']}", json={"status": "active"}, headers=auth)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_steps"


def test_reorder_must_list_all(client, auth, process):
    pid = process["id"]
    steps = client.post(f"/v1/processes/{pid}/steps/preset", json={"preset": "spoken_only"}, headers=auth).json()
    ids = [s["id"] for s in steps]
    assert client.put(f"/v1/processes/{pid}/steps/order", json={"step_ids": ids[:-1]}, headers=auth).status_code == 422
    r = client.put(f"/v1/processes/{pid}/steps/order", json={"step_ids": list(reversed(ids))}, headers=auth)
    assert [s["id"] for s in r.json()] == list(reversed(ids))


def test_delete_account_queues_file_purge(client, auth):
    from app import queue

    assert client.delete("/v1/me", headers=auth).status_code == 204
    assert queue.memory_jobs[-1]["kind"] == "purge_user_files"
    assert client.get("/v1/me", headers=auth).status_code == 401
