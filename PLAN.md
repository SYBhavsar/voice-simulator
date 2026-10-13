# voice-evals-demo: Plan

Source (read-only): `/var/www/voice-evals/graas-agent-foundry`
Target: `/var/www/voice-evals` (project root, beside the source folder)

## Target tree

```
├── dev.sh                          # migrate → seed → backend + frontend
├── README.md                       # setup, flow diagram, judge switch, demo script
├── backend/
│   ├── pyproject.toml              # uv; fastapi, sqlalchemy 2, alembic, google-genai, openai, pytest
│   ├── alembic.ini · migrations/versions/0001_initial.py
│   ├── storage/                    # generated .wav samples (STORAGE_DIR)
│   ├── app/
│   │   ├── main.py · config.py · database.py · deps.py   # stub org + fake CurrentUser
│   │   ├── models/                 # plivo/whatsapp/playground_voice_call, voice_eval,
│   │   │                           # voice_eval_run, voice_eval_run_result, eval_rule
│   │   ├── schemas/                # voice_eval.py, eval_rule.py
│   │   ├── routers/                # voice_evals.py, eval_rules.py, evaluation_logs.py
│   │   ├── services/               # voice_runner.py, voice_calls.py (union of 3 tables),
│   │   │                           # rules.py (default prompt + seed rule), runs.py
│   │   ├── judge/                  # base, mock, gemini, openai, chunking, factory
│   │   └── seed.py                 # idempotent; --no-calls flag
│   └── tests/                      # Pest-style pytest integration tests, temp SQLite
└── frontend/
    ├── package.json · vite.config.js
    └── src/  lib/axios.js · Layout (sidebar: Voice Evals, Eval Settings, Run history)
              pages/VoiceEvals/{Index,CallPicker,Show}.jsx · pages/EvalSettings.jsx
              pages/EvaluationLogs/{Index,RunResults}.jsx · transcript/findings components
```

## Data (mirrors the source schema)

- Tables: `plivo_voice_calls`, `whatsapp_voice_calls`, `playground_voice_calls`,
  `voice_evals`, `voice_eval_runs`, `voice_eval_run_results`, `eval_rules`.
  Names, columns, JSON shapes and unique constraints match the source.
  MySQL `BIGINT UNSIGNED` becomes a plain integer.
- FKs to tables not ported are plain nullable ints with no constraint:
  `customer_id`, `campaign_id`, `goal_template_id`, `triggered_by`, `created_by`.
- `organization_id` is a plain int from config, default 1.
- Recording paths resolve against `STORAGE_DIR`, so imported rows play back if
  the files sit at the same relative paths.
- Seed skips rows that already exist, so it won't overwrite imported data.

## Source files to port

- Models: `voice_eval`, `voice_eval_run`, `voice_eval_run_result`, `eval_rule`,
  `plivo_voice_call`, `whatsapp_voice_call`, `playground_voice_call`.
- Controllers/schemas: `voice_eval_controller.py`, voice_judge parts of
  `conversation_eval_controller.py` (rules CRUD, seed-defaults, toggle),
  `eval_rule_schemas.py`.
- Services: `services/eval/{voice_runner,voice_calls,rules,runs}.py`.
- Judge: `evals/voice_judge.py`; chunking code still to locate (grep pointed at `app/agent/llm/`).
- Migrations: `f6b1c7e3a825`, `c8f1d5a37e60`, `e5c2a9d71f38`, folded into one initial migration.
- Frontend (`agent-ui/src/features/cartlyst/Pages/`): `VoiceEvals/{Index,CallPicker,Show}.jsx`,
  `ConversationEvals/EvalSettings.jsx` (voice_judge form only),
  `EvaluationLogs/{Index,RunResults}.jsx`, plus shared helpers they import.
  Skipped: `*.test.jsx`, `ExportModal`, `exportPdf`.

## Endpoints (same shapes as source)

- `/api/v1/voice-evals`: `GET /calls`, `GET /evals`, `POST /run`, `POST /run-now`, `GET /{call_id}`
- Rules: `/rules`, `/rules/seed-defaults`, `/rules/{id}/toggle` (voice_judge only)
- Run history list and results endpoints used by `EvaluationLogs`
- Added: recording-stream endpoint for audio playback

## Judge and runner

- Providers: `mock` (default), `gemini`, `openai`. Mock is deterministic: hash of `call_id`
  decides pass/fail, canned transcript, 0–3 findings. Real providers read keys from env only if set.
- Runner steps: find call → resolve recording path → 25 MB cap → call judge →
  validate finding turns against transcript → upsert `voice_evals` (unique per call) →
  record run result → complete run when all calls done.
- Outcomes: no recording / file missing / too large / judge error / no speech → `errored`;
  no rule → `skipped`.
- Execution: FastAPI `BackgroundTasks`; UI polls run status.

## Tests, docs, process

- Backend tests hit the API against a test DB, mocking only the Gemini/OpenAI clients.
  Cover: run-now, run with selected calls, each outcome type, unique-per-call upsert,
  run completion totals.
- No frontend tests. Fully typed, mypy strict.
- Order: backend + tests → frontend → browser check (seed → run-now → results → detail)
  → report of anything dropped or simplified.
