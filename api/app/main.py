from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import SessionLocal
from .prompts import seed_prompt_versions
from .exercises import sync_bank
from .routers import auth, processes, sessions, workspace


@asynccontextmanager
async def lifespan(app: FastAPI):
    with SessionLocal() as db:
        seed_prompt_versions(db)
        sync_bank(db)
    yield


app = FastAPI(title="Cracker Interviewer API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, processes.router, sessions.router, workspace.router):
    app.include_router(r, prefix="/v1")


@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True}
