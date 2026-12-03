"""Background jobs. The Python API only inserts; the Go worker (River) runs them.

Job kinds and their JSON args are a contract shared with worker/internal/jobs in Go.
Inserts happen inside the caller's transaction, so a job exists only if the state change committed.
"""

import json
from dataclasses import asdict, dataclass

import riverqueue
from riverqueue.driver import riversqlalchemy
from sqlalchemy.orm import Session

from .config import get_settings


@dataclass
class EvaluateSessionArgs:
    session_id: str
    kind: str = "evaluate_session"

    def to_json(self) -> str:
        return json.dumps({"session_id": self.session_id})


@dataclass
class PurgeUserFilesArgs:
    user_id: str
    kind: str = "purge_user_files"

    def to_json(self) -> str:
        return json.dumps({"user_id": self.user_id})


# Tests swap this list in to observe inserted jobs without River tables.
memory_jobs: list[dict] = []


def enqueue(db: Session, args) -> None:
    if get_settings().queue_backend == "memory":
        memory_jobs.append({"kind": args.kind, **{k: v for k, v in asdict(args).items() if k != "kind"}})
        return
    client = riverqueue.Client(riversqlalchemy.Driver(db.get_bind()))
    client.insert_tx(
        db.connection(),
        args,
        insert_opts=riverqueue.InsertOpts(
            max_attempts=4,
            # Deduplicate while a job for the same args is pending or running, but allow a new
            # one after completion (re-evaluating a session with newer prompts is a feature).
            unique_opts=riverqueue.UniqueOpts(
                by_args=True,
                by_state=[
                    riverqueue.JobState.AVAILABLE,
                    riverqueue.JobState.PENDING,
                    riverqueue.JobState.RUNNING,
                    riverqueue.JobState.RETRYABLE,
                    riverqueue.JobState.SCHEDULED,
                ],
            ),
        ),
    )
