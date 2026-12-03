import os
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://cracker:cracker@localhost:5432/cracker_test")
os.environ["QUEUE_BACKEND"] = "memory"
os.environ["VOICE_PROVIDER"] = "fake"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="cracker-test-")
os.environ["MONTHLY_MINUTES_QUOTA"] = "40"
os.environ["RUNNER_URL"] = "fake"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import queue  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    queue.memory_jobs.clear()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def signup(client, email=None, consent=True) -> dict:
    email = email or f"u{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/v1/auth/signup", json={"email": email, "password": "password123"})
    assert r.status_code == 201, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    if consent:
        assert client.patch("/v1/me", json={"recording_consent": True}, headers=h).status_code == 200
    return h


@pytest.fixture
def auth(client):
    return signup(client)


@pytest.fixture
def process(client, auth):
    r = client.post(
        "/v1/processes",
        json={"company": "Acme", "role": "Backend Sr", "language": "es", "jd_text": "x" * 300},
        headers=auth,
    )
    assert r.status_code == 201, r.text
    return r.json()
