# Voice Evals Demo

**Voice evals** on top of GAF (graas-agent-foundry): LLM-as-judge scoring of voice calls, and simulated calls to
test an agent before it ships. A judge rule (prompt + provider + model) is applied to a call's audio, and the judge
returns `{transcript[], pass, errors[{message, turn}]}`. Results are stored per call, grouped into runs, and browsed
in a UI.

**GAF owns the calls.** It creates and stores every call, its transcript, its events (tool calls, latency,
interruptions) and its recording. voice-evals does two things with them and stores only its own output (verdicts,
scores, runs, rubrics, golden labels):

1. **Evaluate existing calls**: any call GAF holds is read by `call_id` through a read-only connection and judged.
2. **Simulate**: a Gemini Live caller (or the original customer's recorded voice, for a replay) phones GAF's voice
   agent over GAF's voice WebSocket as a user, and the call it leaves in GAF is read back and judged.

Nothing is ever written to GAF. See [Connecting to GAF](#connecting-to-gaf). The defaults are real providers (a Gemini
judge, Deepgram speech-to-text, a Gemini Live caller), so it needs `GEMINI_API_KEY` and `DEEPGRAM_API_KEY` in
`backend/.env`, plus the GAF settings below. The offline mock providers are for the tests.

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, uv. SQLite by default.
- **Frontend:** React 18, Vite, Tailwind 4, react-router-dom, axios.

For a page-by-page walkthrough of every feature (with the API behind each), see [USAGE.md](USAGE.md).

## Setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
./dev.sh          # installs what is missing, migrates, seeds the judge rule, demo user and scenarios, starts both servers
```

Backend on <http://localhost:8010> (API docs at `/docs`; GAF itself keeps port 8000), frontend on <http://localhost:5180>.
Set `NO_SEED=1 ./dev.sh` to skip the seed. There are no demo calls: calls come from GAF.

The same steps by hand:

```bash
# backend
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run python -m app.seed            # the judge rule, demo user and starter scenarios
uv run uvicorn app.main:app --reload

# frontend (another terminal)
cd frontend
cp .env.example .env
npm install
npm run dev
```

Tests: `cd backend && uv run pytest -n 5` (type check: `uv run mypy app`, lint: `uv run ruff check .`).

## Configuration

`backend/.env` (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./demo.db` | Any SQLAlchemy URL |
| `STORAGE_DIR` | `./storage` | Where voice-evals keeps its own files (calls and recordings are GAF's, not here) |
| `DEMO_ORG_ID` | `1` | voice-evals' own single organization id; eval rows are filtered by it |
| `DEFAULT_JUDGE_PROVIDER` | `google` | Provider written into the seeded judge rule (`google`, `openai`; `mock` for tests) |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | empty | Only read when that provider is used |
| `SIMULATOR_PROVIDER` | `gaf` | Who places simulated calls: `gaf` (GAF's voice socket) or `mock` (tests) |
| `GAF_DB_URL` | empty | GAF's MySQL, through a **read-only** user, e.g. `mysql+pymysql://user:pw@127.0.0.1:3306/cartlyst2` |
| `GAF_ORG_ID` | `0` | The GAF organization whose calls are read. Not `DEMO_ORG_ID`: the two number organizations separately |
| `GAF_STORAGE_DIR` | empty | GAF's `agent-apps/storage` directory; recording paths in GAF are relative to it |
| `GAF_WS_URL` | `ws://localhost:8000/api/v1/chat-playground/voice/ws` | GAF's voice WebSocket |
| `GAF_TOKEN` | empty | The acting user's token. The simulator calls GAF as this user and nothing more |
| `GAF_FINALIZE_SECONDS` | `60` | How long to wait for GAF to close a call and attach its recording |

`frontend/.env`: `VITE_API_URL` (where `/api` is proxied) and `VITE_PORT`.

## How an eval works

```
 UI: "Run evaluations now" / "Evaluate selected"
        │  POST /api/v1/voice-evals/run-now  (or /run with call_ids)
        ▼
 ┌─ API ────────────────────────────────────────────────────────────┐
 │ require an active voice_judge rule (else 422)                     │
 │ open a voice_eval_runs row (status = running) ──► returns run_id  │
 │ queue the work in a FastAPI background task                       │
 └───────────────────────────────┬──────────────────────────────────┘
                                 ▼   chunked by call count and audio MB
 ┌─ runner, per call ───────────────────────────────────────────────┐
 │ 1. find the call in GAF (plivo / whatsapp / playground tables)    │
 │ 2. load the active rule (prompt, provider, model)                 │
 │ 3. find the recording under GAF_STORAGE_DIR; 25 MB cap            │
 │ 4. judge(audio, prompt + contract)                                │
 │      mock ─ hash of call_id │ google ─ Gemini audio │ openai audio│
 │      ◄── {transcript[], pass, errors[{message, turn}]}            │
 │ 5. drop finding turns that do not point at a real transcript turn │
 │ 6. upsert voice_evals          (one row per call, re-run replaces)│
 │ 7. insert voice_eval_run_results (one row per run + call)         │
 └───────────────────────────────┬──────────────────────────────────┘
                                 ▼
 run closes when every queued call has a result:
 voice_eval_runs.status = completed, passed_calls / failed_calls totalled
                                 ▼
 UI polls GET /voice-evals/runs/{id}, then reloads the results table
```

Per-call outcomes (what a run records):

| Status | When |
|---|---|
| `passed` / `failed` | The judge returned a verdict |
| `errored` | No recording, file missing, over 25 MB, judge call failed or returned non-JSON, or no speech |
| `skipped` | No active judge rule at the moment the call is processed |

Errored and skipped calls are never counted as failures and are excluded from the run's totals.

### Endpoints

Same paths and response shapes as the source app.

- `GET /api/v1/voice-evals/calls`, `/evals` (page, per_page, channel, search, result)
- `POST /api/v1/voice-evals/run` (`{call_ids}`), `POST /run-now`
- `GET /api/v1/voice-evals/runs`, `/runs/{id}`, `/{call_id}`
- `GET /api/v1/voice-evals/recordings/{call_id}` (added: streams audio for playback)
- `GET|POST /api/v1/conversation-evals/rules`, `PUT|DELETE /rules/{id}`, `POST /rules/{id}/toggle`,
  `POST /rules/seed-defaults` (voice judge rules only)

## Beyond the source: metrics, rubric, validation, simulation

These parts are additions to the source schema (migrations `0002`-`0007`).

- **Rubric rules.** A rule's definition may carry `rubric.criteria` (id, description, severity, group). The
  judge scores each criterion; pass/fail is rolled up in code (`fail_on`, default critical and major). Rules
  without a rubric behave as before. Each rule edit is a new version, and each run result records the rule
  version, prompt hash and model that produced it.
- **Metrics.** One catalogue scores every call: timing metrics from an ASR transcript (latency, silence,
  overlap) and, for simulated calls, deterministic accuracy metrics (task completion, tool recall and
  precision). A metric whose inputs are missing is `not_applicable`, never guessed. The ASR is a mock by default;
  with `ASR_PROVIDER=deepgram` and `DEEPGRAM_API_KEY` the timings come from Deepgram. A stereo WAV is read per
  channel; anything else is diarized, and the speaker who talks first is taken to be the agent
  (`ASR_FIRST_SPEAKER_IS_AGENT=false` flips it). With the mock, timing metrics on real recordings are invented.
- **Judge validation** (page *Judge Validation*). Label calls per criterion, then run a calibration: the judge
  re-judges the labelled calls N times and reports agreement, precision, recall, kappa and stability. The seed
  adds labels marked `demo-seed`; they are not real human judgement.
- **Simulation** (page *Simulation*). Scenarios (persona, goal, required and forbidden tool calls) are played
  against an agent version and scored on the same metrics and rubric as real calls. Each scenario is repeated
  for pass@k and pass^k, and a simulated run can be compared with a production run metric by metric.
  With `SIMULATOR_PROVIDER=gaf` (the default) a Gemini Live caller phones GAF's voice agent as a user, on a fresh
  `simulator_<scenario>_<id>` chat so simulated calls are easy to tell apart in GAF. A case promoted from a real
  call is replayed with the original customer's voice instead, and needs no Gemini key. GAF keeps the call: the
  words, tool calls and recording are read back from GAF once it has finalised the call, and a simulated call
  stores only GAF's call id and when each turn was heard. `SIMULATOR_PROVIDER=mock` plays a scripted caller against
  a stand-in agent whose reliability depends on the version string; its recordings are tones, so it can only be
  judged by the mock judge (it is for the tests and the offline demo).
- **Recorded calls.** Instead of generating a call, a pre-recorded one can stand in for it, so only the source
  of the call differs from a real evaluation. Drop a recording and a sidecar JSON beside it in
  `storage/scenario_recordings/` (`scenario_key`, `agent_version`, `label`, `audio`, and the agent's
  `tool_calls`; `turns` with timings is optional, otherwise the ASR transcribes it), then use *Import from
  folder*. A recorded run scores them with the same rubric and metrics, and the player plays the audio file
  itself. The seed writes two demo takes per scenario (`demo-good`, `demo-flawed`) as placeholder tones, which
  only the mock judge may grade; a real judge is refused. The folder is git-ignored.

Existing databases need `uv run alembic upgrade head` and a re-run of `app.seed` to pick these up; a rule
seeded earlier keeps its old free-text prompt until it is edited.

## Switching the judge to Gemini or OpenAI

1. Put the key in `backend/.env` (`GEMINI_API_KEY=...` or `OPENAI_API_KEY=...`) and restart the backend.
2. In the UI open **Eval Settings**, edit the voice judge, and choose the provider
   (Google (Gemini) or OpenAI). Leave the model blank to use the default
   (`gemini-3.6-flash` / `gpt-audio`), or enter one your key can use.
3. Evaluate a call or two first. The judge listens to the whole recording, so real providers are
   slow and cost money.

To seed on a real provider from the start, set `DEFAULT_JUDGE_PROVIDER=google` before the first
`app.seed`; it only applies when the rule is created. A missing key shows up as an `errored` call
("GEMINI_API_KEY is not set"), not a crash. OpenAI accepts WAV and MP3 recordings only.

## Connecting to GAF

voice-evals never copies calls. Set these in `backend/.env` and restart the backend:

```
GAF_DB_URL=mysql+pymysql://readonly_user:password@127.0.0.1:3306/cartlyst2
GAF_ORG_ID=20
GAF_STORAGE_DIR=/var/www/graas-agent-foundry/agent-apps/storage
GAF_TOKEN=<the acting user's token>
```

- **Reading.** `GAF_DB_URL` should be a MySQL user with read-only rights. The connection is also opened read-only
  (`SET SESSION TRANSACTION READ ONLY`), so a write fails even if the user could write. Only `GAF_ORG_ID`'s calls are
  read. voice-evals reads `plivo_voice_calls`, `whatsapp_voice_calls`, `playground_voice_calls`, `customers`,
  `voice_chats` (the transcript) and `voice_call_logs` (tool calls, latency, interruptions, dead air).
- **Recordings** are read in place from `GAF_STORAGE_DIR` and never moved or changed. A path that leaves that
  directory is refused.
- **Simulating** needs GAF's backend running (`GAF_WS_URL`) and a token GAF accepts on its voice WebSocket. A call that
  GAF never finalises within `GAF_FINALIZE_SECONDS` is recorded as errored.
- **Eval output** (verdicts, runs, rubrics, golden labels, scenarios) lives in voice-evals' own database
  (`DATABASE_URL`), tied to a GAF call by its `call_id`.

Upgrading an older database: `uv run alembic upgrade head`. Migration `0020` drops the old local copies of the call
tables and the `customers` stand-in; it is one-way, and eval results are kept.

## Demo script

1. Connect GAF (above), run `./dev.sh` and open <http://localhost:5180>. **Calls** lists GAF's calls: the summary
   cards show passed, failed and pass rate for the ones evaluated so far.
2. Click the **Failed** card to filter to failures. Use **Search** and **Channel** to narrow further.
   Click **Clear**.
3. Click **View** on a failed call. Read the verdict and findings, press play on the recording, then
   click **Jump to turn N** on a finding to scroll to that line of the transcript.
4. Go back and click an `Errored` row's **View**: the reason is shown (for example a missing recording).
5. Click **Choose calls**, switch channel tabs, tick two unevaluated calls, and click
   **Evaluate selected**. A progress banner appears and the table refreshes when the run closes.
6. Click **Run evaluations now** to evaluate every remaining recorded call.
7. Open **Run History**, expand the latest run, and review its per-call results (worst first). The
   results are frozen: evaluating the same calls again later does not change them.
8. Open **Eval Settings** to see the voice judge rule, edit its prompt or provider, or disable it
   (runs then return a 422 asking you to configure a judge).
9. Select calls in the results table and click **Re-evaluate**. The old verdict is replaced, not
   duplicated.

## Project layout

```
backend/app/
  models/      voice_evals, runs, run results, eval_rules, scenarios, simulated calls (eval output only)
  gaf/         read-only access to GAF: models, connection, reader (calls, transcript, events, recording)
  routers/     voice_evals.py, eval_rules.py, simulations.py
  services/    voice_runner.py, voice_calls.py, runs.py, rules.py, dispatch.py
  simulation/  gaf.py (the GAF simulator), live.py (the Gemini caller and the call loop), mock.py
  judge/       mock, gemini, openai providers; chunking; factory
  seed.py      the judge rule, demo user and starter scenarios
backend/tests/ API integration tests (a second SQLite database stands in for GAF's tables; the external judge clients are faked)
frontend/src/  Pages/{VoiceEvals,EvaluationLogs,EvalSettings,Layout}, Components, Services
```

## What was dropped or simplified

- No auth, permissions or multi-tenancy: one fixed organization and a fake `Demo User`.
- No telephony or call storage of its own (GAF owns calls), no Celery/Redis (runs use FastAPI background tasks), no daily scheduled run.
- No `llm_logs` or audit logs; `judge_log_id` stays empty.
- OpenAI does not transcode other formats to MP3 (WAV and MP3 only).
- Frontend: chat evals, the Chat/Voice tabs, run export and rule JSON import/export are not included.
