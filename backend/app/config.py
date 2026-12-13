from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./demo.db"
    storage_dir: Path = Path("./storage")
    # Real call recordings kept as folders (original recording, one clip per turn, call.json): see services/real_calls.
    real_calls_dir: Path = Path("./real_calls")

    # The demo has a single organization and a single fake user; there is no login.
    demo_org_id: int = 1
    demo_user_id: int = 1
    demo_user_name: str = "Demo User"

    # Provider written into the seeded voice judge rule: google | openai (real), mock (a fixed fake, for tests).
    default_judge_provider: str = "google"
    gemini_api_key: str = ""
    openai_api_key: str = ""

    # Speech-to-text for the timing metrics: deepgram (real) | mock (a fixed fake, for tests).
    asr_provider: str = "deepgram"
    deepgram_api_key: str = ""
    deepgram_model: str = "nova-3"
    # "multi" hears English mixed with Hindi and other languages (calls here switch between them); an English-only
    # setup can set "en". Without a language Deepgram assumes English and misses most of a Hindi call.
    deepgram_language: str = "multi"
    deepgram_timeout_seconds: float = 180
    # Diarization says who spoke, not which one is the agent. By default whoever speaks first is the agent
    # (agents greet); set false when the customer speaks first on your calls.
    asr_first_speaker_is_agent: bool = True

    # Who plays the caller (and the agent under test) in a pre-deployment simulation: gaf (a Gemini Live caller, or the
    # original customer's clips, dialling GAF's voice socket as a user) | mock (placeholder tones, for tests).
    simulator_provider: str = "gaf"
    live_model: str = "models/gemini-3.8-live"
    live_max_call_seconds: float = 120  # a call still going after this long is ended
    live_stuck_seconds: float = 40  # a call where nobody has spoken for this long is ended
    # GAF (graas-agent-foundry) is the system of record for calls: it stores the call, transcript, events and recording.
    # voice-evals reads them with a read-only connection and places simulated calls through GAF's voice WebSocket.
    gaf_db_url: str = ""  # e.g. mysql+pymysql://readonly:...@127.0.0.1:3306/cartlyst2 (a read-only MySQL user)
    gaf_org_id: int = 0  # only this organization's calls are read
    gaf_storage_dir: Path = Path("")  # GAF's storage/ directory; recording paths are relative to it
    gaf_ws_url: str = "ws://localhost:8005/api/v1/chat-playground/voice/ws"
    gaf_token: str = ""  # the acting user's token; the simulator places calls as this user and nothing more
    gaf_finalize_seconds: float = 60  # how long to wait for GAF to close a call and attach its recording
    # Who drafts test cases from an agent prompt, an article or a description: gemini (real) | mock (for tests).
    generator_provider: str = "gemini"
    generator_model: str = "gemini-3.6-flash"
    # What one simulated call is assumed to cost and how long it takes, for estimates and the spend cap.
    sim_cost_per_call: float = 0.38
    sim_seconds_per_call: float = 60
    # Limits enforced by the server and shown in setup: calls placed at once (GAF's own limit is not published, so
    # this is ours) and how long one call may take. 0 means the timeout is worked out from the script's length.
    sim_max_concurrent: int = 10
    sim_call_timeout_seconds: float = 0
    sim_call_timeout_base_seconds: float = 180  # a live call can last live_max_call_seconds, plus connect and save
    sim_call_timeout_per_turn_seconds: float = 15
    # An identical run started again within this many seconds is refused (a double-click); 0 turns the guard off.
    sim_duplicate_window_seconds: float = 60

    # The whole recording is read into memory and sent inline to the judge.
    max_recording_mb: float = 25
    voice_evaluation_batch_size: int = 20
    voice_evaluation_batch_mb: float = 120

    cors_origins: list[str] = [
        "http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5180", "http://127.0.0.1:5180",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
