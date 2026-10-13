from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import eval_rules, judge_validation, simulations, voice_evals

app = FastAPI(title="Voice Evals Demo")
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
