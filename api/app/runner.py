"""Client for the code sandbox gateway (Go service in front of Piston)."""

import httpx

from .config import get_settings
from .errors import api_error


def run_code(*, language: str, code: str, signature: dict, tests: list[dict], compare: str) -> dict:
    settings = get_settings()
    payload = {
        "language": language,
        "code": code,
        "signature": signature,
        "tests": [{"args": t["args"], "expected": t["expected"]} for t in tests],
        "compare": compare,
    }
    if settings.runner_url == "fake":
        return _fake(payload)
    try:
        r = httpx.post(settings.runner_url.rstrip("/") + "/v1/run", json=payload, timeout=45)
    except httpx.HTTPError:
        raise api_error(503, "sandbox_unavailable", "The code sandbox is not available")
    if r.status_code == 503:
        raise api_error(503, r.json().get("code", "sandbox_unavailable"), r.json().get("message", "Sandbox busy"))
    if r.status_code != 200:
        raise api_error(502, "sandbox_error", r.text[:300])
    return r.json()


def _fake(payload: dict) -> dict:
    """Tests only: 'PASS' in the code passes everything, anything else fails."""
    ok = "PASS" in payload["code"]
    n = len(payload["tests"])
    return {
        "status": "passed" if ok else "failed",
        "passed": n if ok else 0,
        "total": n,
        "tests": [{"index": i, "passed": ok, "got": t["expected"] if ok else None} for i, t in enumerate(payload["tests"])],
        "stdout": "",
        "stderr": "",
        "duration_ms": 1,
    }
