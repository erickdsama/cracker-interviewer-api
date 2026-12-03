"""The candidate's workspace in a session: the exercise, the code or diagram, and test runs."""

import uuid

from fastapi import APIRouter
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..deps import DB, CurrentUser
from ..errors import api_error
from ..exercises import public_view
from ..models import Exercise, InterviewSession, SessionEvent, SessionWorkspace
from ..runner import run_code
from ..schemas import ExerciseOut, RunIn, RunOut, WorkspaceIn, WorkspaceOut
from ..session_state import ACTIVE, current_elapsed_ms

router = APIRouter(tags=["workspace"])

EDITABLE = ACTIVE | {"ready"}


def _session(db: Session, session_id: uuid.UUID, user) -> InterviewSession:
    s = db.scalar(select(InterviewSession).where(InterviewSession.id == session_id, InterviewSession.user_id == user.id))
    if not s:
        raise api_error(404, "not_found", "session not found")
    return s


def _exercise(db: Session, s: InterviewSession) -> Exercise:
    ex_id = s.config.get("exercise_id")
    ex = db.get(Exercise, uuid.UUID(ex_id)) if ex_id else None
    if not ex:
        raise api_error(404, "no_exercise", "this session has no exercise")
    return ex


def _workspace(db: Session, s: InterviewSession) -> SessionWorkspace:
    # Insert-if-missing, so two tabs creating it at once don't collide.
    db.execute(
        pg_insert(SessionWorkspace)
        .values(session_id=s.id, user_id=s.user_id, runs=0)
        .on_conflict_do_nothing(index_elements=["session_id"])
    )
    return db.scalar(select(SessionWorkspace).where(SessionWorkspace.session_id == s.id).with_for_update())


def _workspace_out(ws: SessionWorkspace | None) -> WorkspaceOut:
    if not ws:
        return WorkspaceOut()
    return WorkspaceOut(
        language=ws.language,
        code=ws.code,
        board=ws.board,
        last_run=RunOut(**ws.last_run) if ws.last_run else None,
        runs=ws.runs,
    )


def mask_run(raw: dict, tests: list[dict]) -> dict:
    """Shapes a sandbox result for the browser: hidden tests show only pass/fail."""
    out = []
    for t in raw.get("tests", []):
        i = t["index"]
        case = tests[i] if 0 <= i < len(tests) else {}
        hidden = bool(case.get("hidden"))
        out.append(
            {
                "index": i,
                "passed": t.get("passed", False),
                "hidden": hidden,
                "args": None if hidden else case.get("args"),
                "expected": None if hidden else case.get("expected"),
                "got": None if hidden else t.get("got"),
                "error": t.get("error") if not hidden else ("error" if t.get("error") else None),
            }
        )
    return {
        "status": raw.get("status", "runtime_error"),
        "passed": raw.get("passed", 0),
        "total": raw.get("total", len(tests)),
        "tests": out,
        "stdout": raw.get("stdout", ""),
        "stderr": raw.get("stderr", ""),
        "duration_ms": raw.get("duration_ms", 0),
    }


@router.get("/sessions/{session_id}/exercise", response_model=ExerciseOut)
def get_exercise(session_id: uuid.UUID, db: DB, user: CurrentUser):
    s = _session(db, session_id, user)
    return public_view(_exercise(db, s), s.language)


@router.get("/sessions/{session_id}/workspace", response_model=WorkspaceOut)
def get_workspace(session_id: uuid.UUID, db: DB, user: CurrentUser):
    s = _session(db, session_id, user)
    return _workspace_out(db.get(SessionWorkspace, s.id))


@router.put("/sessions/{session_id}/workspace", response_model=WorkspaceOut)
def save_workspace(session_id: uuid.UUID, body: WorkspaceIn, db: DB, user: CurrentUser):
    s = _session(db, session_id, user)
    if s.status not in EDITABLE:
        raise api_error(409, "session_closed", "the session is over; the workspace is read-only")
    ws = _workspace(db, s)
    for field in ("language", "code", "board", "board_text"):
        value = getattr(body, field)
        if value is not None:
            setattr(ws, field, value)
    db.commit()
    return _workspace_out(ws)


@router.post("/sessions/{session_id}/run", response_model=RunOut)
def run(session_id: uuid.UUID, body: RunIn, db: DB, user: CurrentUser):
    s = _session(db, session_id, user)
    if s.status not in EDITABLE:
        raise api_error(409, "session_closed", "the session is over")
    ex = _exercise(db, s)
    if ex.kind != "coding" or not ex.signature:
        raise api_error(409, "not_runnable", "this exercise has no tests to run")

    # Count the run first and commit, so the row lock isn't held while the sandbox works.
    ws = _workspace(db, s)
    if ws.runs >= get_settings().max_runs_per_session:
        raise api_error(429, "too_many_runs", "run limit reached for this session")
    ws.runs += 1
    ws.language, ws.code = body.language, body.code
    db.commit()

    raw = run_code(
        language=body.language, code=body.code, signature=ex.signature, tests=ex.tests, compare=ex.compare
    )
    result = mask_run(raw, ex.tests)

    db.execute(update(SessionWorkspace).where(SessionWorkspace.session_id == s.id).values(last_run=result))
    db.add(
        SessionEvent(
            session_id=s.id,
            type="code_run",
            t_ms=current_elapsed_ms(s),
            payload={
                "language": body.language,
                "status": result["status"],
                "passed": result["passed"],
                "total": result["total"],
            },
        )
    )
    db.commit()
    return result
