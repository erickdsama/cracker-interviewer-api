"""Interview session state machine. The state lives in the API, never only in the browser,
so a closed tab or a dropped network never loses work.

ready -> connecting -> live <-> paused
connecting -> ready (first connection failed) | paused (reconnection failed)
live | paused -> closing -> evaluating -> evaluated | failed
failed -> evaluating (retry)
"""

from datetime import datetime, timezone

from .errors import api_error
from .models import InterviewSession, SessionEvent

TRANSITIONS: dict[str, set[str]] = {
    "ready": {"connecting"},
    "connecting": {"live", "ready", "paused"},
    "live": {"paused", "closing"},
    "paused": {"connecting", "closing"},
    "closing": {"evaluating"},
    "evaluating": {"evaluated", "failed"},
    "failed": {"evaluating"},
    "evaluated": {"evaluating"},
}

ACTIVE = {"connecting", "live", "paused"}


def now() -> datetime:
    return datetime.now(timezone.utc)


def current_elapsed_ms(s: InterviewSession, at: datetime | None = None) -> int:
    """Active interview time. The clock only runs while live."""
    if s.status == "live" and s.live_since:
        return s.elapsed_ms + int(((at or now()) - s.live_since).total_seconds() * 1000)
    return s.elapsed_ms


def transition(db, s: InterviewSession, to: str, *, reason: str | None = None, payload: dict | None = None) -> None:
    if to not in TRANSITIONS.get(s.status, set()):
        raise api_error(409, "invalid_transition", f"Cannot go from {s.status} to {to}", status=s.status)
    at = now()
    if s.status == "live":
        s.elapsed_ms = current_elapsed_ms(s, at)
        s.live_since = None
    if to == "live":
        s.live_since = at
        s.started_at = s.started_at or at
    if to == "paused":
        s.pause_reason = reason
    if to in ("closing",):
        s.ended_at = at
    prev = s.status
    s.status = to
    db.add(
        SessionEvent(
            session_id=s.id,
            type="state",
            t_ms=s.elapsed_ms,
            payload={"from": prev, "to": to, "reason": reason, **(payload or {})},
        )
    )
