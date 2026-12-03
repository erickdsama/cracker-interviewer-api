import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..exercises import WORKSPACE_BY_STEP, interviewer_view, pick_exercise
from ..deps import DB, CurrentUser, get_owned
from ..errors import api_error
from ..fake_script import script_for
from ..models import AudioChunk, CvVersion, Evaluation, Exercise, InterviewSession, Process, SessionEvent, Step
from ..prompts import INTERVIEWER_VERSION, build_interviewer_prompt, prompt_version_id
from ..queue import EvaluateSessionArgs, enqueue
from ..quota import charge_session, minutes_status
from ..schemas import (
    ClientIn,
    DisagreeIn,
    EvaluationOut,
    EventsIn,
    HeartbeatOut,
    PauseIn,
    SessionOut,
    StartIn,
    StartOut,
    VoiceCredentialOut,
)
from ..session_state import ACTIVE, current_elapsed_ms, now, transition
from ..storage import get_storage, user_prefix
from ..voice import VoiceProvider, get_voice_provider

router = APIRouter(tags=["sessions"])

WRAP_UP_MS = 2 * 60 * 1000
MAX_CHUNK_BYTES = 8 * 1024 * 1024


def session_out(s: InterviewSession) -> SessionOut:
    elapsed = current_elapsed_ms(s)
    return SessionOut(
        id=s.id,
        process_id=s.process_id,
        step_id=s.step_id,
        status=s.status,
        language=s.language,
        duration_min=s.duration_min,
        elapsed_ms=elapsed,
        remaining_ms=max(0, s.duration_min * 60000 - elapsed),
        pause_reason=s.pause_reason,
        started_at=s.started_at,
        ended_at=s.ended_at,
        created_at=s.created_at,
        step_type=s.config.get("step_type", ""),
        step_title=s.config.get("step_title", ""),
        provider=s.config.get("provider"),
        workspace=s.config.get("workspace"),
        exercise_id=s.config.get("exercise_id"),
    )


def _session(db: Session, session_id: uuid.UUID, user) -> InterviewSession:
    # Row lock: start/pause/finish from two tabs must not interleave.
    s = db.scalar(
        select(InterviewSession)
        .where(InterviewSession.id == session_id, InterviewSession.user_id == user.id)
        .with_for_update()
    )
    if not s:
        raise api_error(404, "not_found", "session not found")
    return s


def _exercise_text(db: Session, s: InterviewSession) -> str | None:
    ex_id = s.config.get("exercise_id")
    ex = db.get(Exercise, uuid.UUID(ex_id)) if ex_id else None
    return interviewer_view(ex, s.language) if ex else None


def _require_client(s: InterviewSession, client_id: str) -> None:
    if s.active_client_id and s.active_client_id != client_id:
        raise api_error(409, "session_open_elsewhere", "This session is open on another device or tab")


@router.post("/steps/{step_id}/sessions", response_model=SessionOut, status_code=201)
def create_session(step_id: uuid.UUID, user: CurrentUser, db: DB):
    """Opens a practice attempt for a step. If an unfinished attempt exists it is returned instead,
    so jumping between steps never creates duplicates."""
    st = get_owned(db, Step, step_id, user, "step")
    p = get_owned(db, Process, st.process_id, user, "process")
    existing = db.scalar(
        select(InterviewSession)
        .where(InterviewSession.step_id == st.id, InterviewSession.status.in_(("ready", *ACTIVE)))
        .order_by(InterviewSession.created_at.desc())
    )
    if existing:
        return session_out(existing)
    exercise = pick_exercise(db, step_type=st.type, level=p.level, company=p.company, process_id=p.id)
    s = InterviewSession(
        user_id=user.id,
        process_id=p.id,
        step_id=st.id,
        language=p.language,
        duration_min=st.duration_min,
        config={
            "step_type": st.type,
            "step_title": st.title,
            "level": p.level,
            "instructions": st.instructions,
            "interviewer_prompt_version": INTERVIEWER_VERSION,
            "interviewer_prompt_version_id": str(prompt_version_id(db, "interviewer", INTERVIEWER_VERSION) or ""),
            "segments": 0,
            "exercise_id": str(exercise.id) if exercise else None,
            "workspace": WORKSPACE_BY_STEP.get(st.type),
        },
    )
    db.add(s)
    db.commit()
    return session_out(s)


@router.get("/processes/{process_id}/sessions", response_model=list[SessionOut])
def list_sessions(process_id: uuid.UUID, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    rows = db.scalars(
        select(InterviewSession)
        .where(InterviewSession.process_id == p.id)
        .order_by(InterviewSession.created_at.desc())
    )
    return [session_out(s) for s in rows]


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: uuid.UUID, user: CurrentUser, db: DB):
    return session_out(get_owned(db, InterviewSession, session_id, user, "session"))


@router.post("/sessions/{session_id}/start", response_model=StartOut)
def start_session(
    session_id: uuid.UUID,
    body: StartIn,
    user: CurrentUser,
    db: DB,
    voice: Annotated[VoiceProvider, Depends(get_voice_provider)],
):
    """Starts or resumes a session: checks consent and quota, builds the interviewer prompt and
    mints a short-lived voice credential. Minutes are reserved for the whole duration up front,
    so a session that started always finishes even if the quota runs out meanwhile."""
    settings = get_settings()
    s = _session(db, session_id, user)

    if user.recording_consent_at is None:
        raise api_error(412, "consent_required", "Accept audio recording before starting")

    if s.status in ("connecting", "live"):
        stale = not s.last_heartbeat_at or now() - s.last_heartbeat_at > timedelta(
            seconds=settings.heartbeat_timeout_seconds
        )
        if s.active_client_id != body.client_id and not (body.take_over or stale):
            raise api_error(409, "session_open_elsewhere", "This session is open on another device or tab")
        if s.status == "live":
            transition(db, s, "paused", reason="reconnect")
        else:
            transition(db, s, "paused", reason="reconnect") if s.elapsed_ms else transition(db, s, "ready")
    elif s.status not in ("ready", "paused"):
        raise api_error(409, "invalid_transition", f"Session is {s.status}", status=s.status)

    newly_reserved = False
    if s.reserved_minutes == 0:
        if minutes_status(db, user)["available"] < s.duration_min:
            raise api_error(402, "quota_exhausted", "Not enough practice minutes left this month")
        s.reserved_minutes = s.duration_min
        newly_reserved = True

    p = db.get(Process, s.process_id)
    cv = db.scalar(
        select(CvVersion)
        .where(CvVersion.process_id == p.id, CvVersion.is_active.is_(True))
        .order_by(CvVersion.created_at.desc())
    )
    previous_turns = None
    if s.elapsed_ms > 0:
        previous_turns = [
            e.payload.get("text", "")
            for e in db.scalars(
                select(SessionEvent)
                .where(SessionEvent.session_id == s.id, SessionEvent.type == "interviewer_turn")
                .order_by(SessionEvent.id)
            )
            if e.payload.get("text")
        ]
    remaining_min = max(1, round((s.duration_min * 60000 - s.elapsed_ms) / 60000))
    instructions = build_interviewer_prompt(
        step_type=s.config["step_type"],
        level=s.config.get("level", "mid"),
        language=s.language,
        duration_min=s.duration_min,
        jd=p.jd_text,
        company=p.company,
        role=p.role,
        cv=cv.text if cv else None,
        instructions=s.config.get("instructions"),
        previous_turns=previous_turns,
        remaining_min=remaining_min,
        exercise=_exercise_text(db, s),
    )
    try:
        cred = voice.mint(instructions=instructions, language=s.language)
    except Exception:
        # Provider failure costs nothing: release a reservation taken by this request.
        if newly_reserved:
            s.reserved_minutes = 0
        db.commit()
        raise

    cfg = dict(s.config)
    cfg["segments"] = int(cfg.get("segments", 0)) + 1
    cfg.update(provider=cred.provider, model=cred.model, voice=cred.voice)
    s.config = cfg
    s.active_client_id = body.client_id
    s.last_heartbeat_at = now()
    transition(db, s, "connecting", payload={"segment": cfg["segments"]})
    db.commit()
    return StartOut(
        session=session_out(s),
        credential=VoiceCredentialOut(
            provider=cred.provider,
            model=cred.model,
            voice=cred.voice,
            token=cred.token,
            expires_at=cred.expires_at,
            connect_url=cred.connect_url,
            script=script_for(s.config["step_type"], s.language) if cred.provider == "fake" else None,
        ),
        segment=cfg["segments"],
    )


@router.post("/sessions/{session_id}/connected", response_model=SessionOut)
def mark_connected(session_id: uuid.UUID, body: ClientIn, user: CurrentUser, db: DB):
    s = _session(db, session_id, user)
    _require_client(s, body.client_id)
    if s.status == "live":
        return session_out(s)
    transition(db, s, "live")
    s.last_heartbeat_at = now()
    db.commit()
    return session_out(s)


@router.post("/sessions/{session_id}/connect-failed", response_model=SessionOut)
def mark_connect_failed(session_id: uuid.UUID, body: ClientIn, user: CurrentUser, db: DB):
    """The first connection failed: back to ready and release the minutes (nothing was used).
    A failed reconnection goes to paused instead, keeping the reservation."""
    s = _session(db, session_id, user)
    _require_client(s, body.client_id)
    if s.status != "connecting":
        return session_out(s)
    if s.elapsed_ms == 0:
        transition(db, s, "ready", reason="connect_failed")
        s.reserved_minutes = 0
    else:
        transition(db, s, "paused", reason="connect_failed")
    s.active_client_id = None
    db.commit()
    return session_out(s)


@router.post("/sessions/{session_id}/pause", response_model=SessionOut)
def pause_session(session_id: uuid.UUID, body: PauseIn, user: CurrentUser, db: DB):
    s = _session(db, session_id, user)
    _require_client(s, body.client_id)
    if s.status == "paused":
        return session_out(s)
    transition(db, s, "paused", reason=body.reason)
    db.commit()
    return session_out(s)


@router.post("/sessions/{session_id}/heartbeat", response_model=HeartbeatOut)
def heartbeat(session_id: uuid.UUID, body: ClientIn, user: CurrentUser, db: DB):
    s = _session(db, session_id, user)
    _require_client(s, body.client_id)
    s.last_heartbeat_at = now()
    db.commit()
    elapsed = current_elapsed_ms(s)
    total = s.duration_min * 60000
    return HeartbeatOut(
        status=s.status,
        elapsed_ms=elapsed,
        remaining_ms=max(0, total - elapsed),
        should_wrap_up=s.status == "live" and total - elapsed <= WRAP_UP_MS,
        should_finish=s.status == "live" and elapsed >= total + get_settings().overtime_grace_seconds * 1000,
    )


@router.post("/sessions/{session_id}/events", status_code=204)
def add_events(session_id: uuid.UUID, body: EventsIn, user: CurrentUser, db: DB):
    s = get_owned(db, InterviewSession, session_id, user, "session")
    if s.status not in ("connecting", "live", "paused", "closing"):
        raise api_error(409, "session_closed", "Session no longer accepts events")
    for ev in body.events:
        db.add(SessionEvent(session_id=s.id, type=ev.type, t_ms=ev.t_ms, payload=ev.payload))
    db.commit()


@router.put("/sessions/{session_id}/audio", status_code=204)
async def upload_audio_chunk(
    session_id: uuid.UUID,
    request: Request,
    user: CurrentUser,
    db: DB,
    segment: Annotated[int, Query(ge=1)],
    seq: Annotated[int, Query(ge=0)],
    segment_start_ms: Annotated[int, Query(ge=0)],
):
    """Microphone audio arrives in ~10 s pieces during the session, not at the end, so a crashed
    browser loses at most the last piece. Re-sending the same (segment, seq) overwrites it."""
    s = get_owned(db, InterviewSession, session_id, user, "session")
    if s.status not in ("connecting", "live", "paused", "closing"):
        raise api_error(409, "session_closed", "Session no longer accepts audio")
    data = await request.body()
    if not data:
        raise api_error(422, "empty_chunk", "Empty audio chunk")
    if len(data) > MAX_CHUNK_BYTES:
        raise api_error(413, "chunk_too_large", "Audio chunk too large")
    mime = (request.headers.get("content-type") or "audio/webm").split(";")[0][:80]
    ext = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/wav": "wav"}.get(mime, "bin")
    key = f"{user_prefix(user.id)}/sessions/{s.id}/audio/{segment:03d}-{seq:05d}.{ext}"
    get_storage().put(key, data)
    stmt = pg_insert(AudioChunk).values(
        id=uuid.uuid4(),
        session_id=s.id,
        segment=segment,
        seq=seq,
        segment_start_ms=segment_start_ms,
        file_key=key,
        bytes=len(data),
        mime=mime,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["session_id", "segment", "seq"],
        set_={"file_key": key, "bytes": len(data), "mime": mime, "segment_start_ms": segment_start_ms},
    )
    db.execute(stmt)
    db.commit()


@router.post("/sessions/{session_id}/finish", response_model=SessionOut)
def finish_session(session_id: uuid.UUID, body: ClientIn, user: CurrentUser, db: DB):
    """Closes the session, charges the minutes actually used and queues the evaluation in the
    same transaction (the job exists only if the close committed)."""
    s = _session(db, session_id, user)
    if s.status in ("closing", "evaluating", "evaluated", "failed"):
        return session_out(s)
    _require_client(s, body.client_id)
    if s.status == "connecting":
        transition(db, s, "paused", reason="finish_while_connecting")
    if s.status == "ready":
        raise api_error(409, "not_started", "Session never started")
    transition(db, s, "closing")
    charge_session(db, s, s.config.get("provider", "unknown"))
    s.active_client_id = None
    _queue_evaluation(db, s)
    db.commit()
    return session_out(s)


def _queue_evaluation(db: Session, s: InterviewSession) -> None:
    ev = db.scalar(select(Evaluation).where(Evaluation.session_id == s.id))
    if ev is None:
        ev = Evaluation(user_id=s.user_id, session_id=s.id)
        db.add(ev)
    ev.status, ev.error = "pending", None
    transition(db, s, "evaluating")
    db.flush()
    enqueue(db, EvaluateSessionArgs(session_id=str(s.id)))


@router.get("/sessions/{session_id}/evaluation", response_model=EvaluationOut)
def get_evaluation(session_id: uuid.UUID, user: CurrentUser, db: DB):
    s = get_owned(db, InterviewSession, session_id, user, "session")
    ev = db.scalar(select(Evaluation).where(Evaluation.session_id == s.id))
    if not ev:
        raise api_error(404, "not_found", "evaluation not found")
    return ev


@router.post("/sessions/{session_id}/evaluation/retry", response_model=SessionOut)
def retry_evaluation(session_id: uuid.UUID, user: CurrentUser, db: DB):
    """Re-runs the evaluation, for a failure or with newer prompts. The audio is never lost."""
    s = _session(db, session_id, user)
    if s.status not in ("failed", "evaluated"):
        raise api_error(409, "invalid_transition", f"Session is {s.status}", status=s.status)
    _queue_evaluation(db, s)
    db.commit()
    return session_out(s)


@router.post("/sessions/{session_id}/evaluation/disagree", status_code=204)
def disagree(session_id: uuid.UUID, body: DisagreeIn, user: CurrentUser, db: DB):
    s = get_owned(db, InterviewSession, session_id, user, "session")
    ev = db.scalar(select(Evaluation).where(Evaluation.session_id == s.id))
    if not ev:
        raise api_error(404, "not_found", "evaluation not found")
    ev.disagreement = body.comment
    db.commit()


