# Voice Evals Demo

A standalone demo of **voice evals**: post-hoc, LLM-as-judge scoring of already-recorded voice
calls. No calls are placed and no callers are simulated. A judge rule (prompt + provider + model)
is applied to a call's audio, and the judge returns `{transcript[], pass, errors[{message, turn}]}`.
Results are stored per call, grouped into runs, and browsed in a UI.

Calls come from real recordings (`real_calls/`) and live simulations. The defaults are real providers (a Gemini judge,
Deepgram speech-to-text and a Gemini Live caller against the voice agent), so it needs `GEMINI_API_KEY` and
`DEEPGRAM_API_KEY` in `backend/.env` and the agent running on port 8001. The offline mock providers are for the tests.

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, uv. SQLite by default.
- **Frontend:** React 18, Vite, Tailwind 4, react-router-dom, axios.

For a page-by-page walkthrough of every feature (with the API behind each), see [USAGE.md](USAGE.md).

## Setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
./dev.sh          # installs what is missing, migrates, seeds the judge rule and demo user, starts both servers
```

Backend on <http://localhost:8000> (API docs at `/docs`), frontend on <http://localhost:5180>.
Set `NO_SEED=1 ./dev.sh` to skip the seed too. `SEED_DEMO_CALLS=1 ./dev.sh` also adds about 20 fake demo calls with sample audio (off by default).

The same steps by hand:

```bash
# backend
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run python -m app.seed            # --no-calls seeds only the judge rule and demo user
uv run uvicorn app.main:app --reload

# frontend (another terminal)
cd frontend
cp .env.example .env
npm install
npm run dev
```

Tests: `cd backend && uv run pytest` (type check: `uv run mypy app tests`, lint: `uv run ruff check .`).

## Configuration

`backend/.env` (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./demo.db` | Any SQLAlchemy URL |
| `STORAGE_DIR` | `./storage` | Recording paths in call rows resolve against this directory |
| `DEMO_ORG_ID` | `1` | The single demo organization id; call and eval rows are filtered by it |
| `DEFAULT_JUDGE_PROVIDER` | `mock` | Provider written into the seeded judge rule (`mock`, `google`, `openai`) |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | empty | Only read when that provider is used |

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
 │ 1. find the call in plivo / whatsapp / playground tables          │
 │ 2. load the active rule (prompt, provider, model)                 │
 │ 3. resolve the recording in STORAGE_DIR; 25 MB cap                │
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
  `SIMULATOR_PROVIDER=mock` plays a scripted caller against a stand-in agent whose reliability depends on the
  version string; its recordings are tones, so it can only be judged by the mock judge. A real simulator
  (live Plivo calls) is not implemented.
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

## Using your own data

The tables mirror the source schema (names, columns, JSON shapes, unique constraints):
`plivo_voice_calls`, `whatsapp_voice_calls`, `playground_voice_calls`, `voice_evals`,
`voice_eval_runs`, `voice_eval_run_results`, `eval_rules`. Foreign keys to tables that are not part
of the demo (`campaign_id`, `goal_template_id`, `triggered_by`, `created_by`) are plain nullable
integers. Two minimal tables, `customers` and `users` (only `id` and `name`), exist so call rows get a
caller label and runs get a "triggered by" name.

To load exported rows: insert them into these tables, set `DEMO_ORG_ID` to your org id, and place the
recordings under `STORAGE_DIR` at the same relative paths as the stored `*_recording_path`. The seed
skips rows that already exist, so running it afterwards will not overwrite imported data.

## Demo script

1. Run `./dev.sh` and open <http://localhost:5180>. **Voice Evals** opens with 12 pre-evaluated calls:
   the summary cards show passed, failed and pass rate, and two rows are `Errored`.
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
  models/      voice call tables, voice_evals, runs, run results, eval_rules
  routers/     voice_evals.py, eval_rules.py
  services/    voice_runner.py, voice_calls.py, runs.py, rules.py, dispatch.py
  judge/       mock, gemini, openai providers; chunking; factory
  seed.py      demo data and sample audio
backend/tests/ API integration tests (only the external judge clients are faked)
frontend/src/  Pages/{VoiceEvals,EvaluationLogs,EvalSettings,Layout}, Components, Services
```

## What was dropped or simplified

- No auth, permissions or multi-tenancy: one fixed organization and a fake `Demo User`.
- No telephony code, no Celery/Redis (runs use FastAPI background tasks), no daily scheduled run.
- No `llm_logs` or audit logs; `judge_log_id` stays empty.
- OpenAI does not transcode other formats to MP3 (WAV and MP3 only).
- Frontend: chat evals, the Chat/Voice tabs, run export and rule JSON import/export are not included.
