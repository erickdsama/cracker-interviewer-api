import math
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import InterviewSession, UsageRecord, User
from .session_state import ACTIVE


def month_start(at: datetime | None = None) -> datetime:
    at = at or datetime.now(timezone.utc)
    return at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def minutes_status(db: Session, user: User) -> dict:
    quota = get_settings().monthly_minutes_quota
    used = db.scalar(
        select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
            UsageRecord.user_id == user.id,
            UsageRecord.kind == "voice_minutes",
            UsageRecord.created_at >= month_start(),
        )
    )
    reserved = db.scalar(
        select(func.coalesce(func.sum(InterviewSession.reserved_minutes), 0)).where(
            InterviewSession.user_id == user.id, InterviewSession.status.in_(ACTIVE)
        )
    )
    used, reserved = float(used or 0), int(reserved or 0)
    return {
        "quota": quota,
        "used": used,
        "reserved": reserved,
        "available": max(0, math.floor(quota - used - reserved)),
    }


def charge_session(db: Session, s: InterviewSession, provider: str) -> None:
    """Turn the reservation into actual usage (rounded up to whole minutes) when the session closes."""
    minutes = math.ceil(s.elapsed_ms / 60000) if s.elapsed_ms > 0 else 0
    if minutes:
        db.add(
            UsageRecord(user_id=s.user_id, session_id=s.id, provider=provider, kind="voice_minutes", quantity=minutes)
        )
    s.reserved_minutes = 0
