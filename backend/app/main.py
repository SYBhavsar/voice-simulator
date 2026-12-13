from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import get_session_factory
from app.routers import eval_rules, judge_validation, simulations, voice_evals
from app.services.simulation import mark_orphaned_runs


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # A run still marked running belonged to the process that just died: mark it interrupted so it can be resumed.
    factory = app.dependency_overrides.get(get_session_factory, get_session_factory)()
    mark_orphaned_runs(factory)
    yield


app = FastAPI(title="Voice Evals Demo", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(voice_evals.router)
app.include_router(eval_rules.router)
app.include_router(judge_validation.router)
app.include_router(simulations.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
