# Voice Evals: how to use each feature

This guide walks through every feature, page by page, with the API calls behind it. For setup and the
architecture, see [README.md](README.md).

**Where calls come from.** GAF (graas-agent-foundry) owns every call: voice-evals reads them from GAF, read-only
(see [README: Connecting to GAF](README.md#connecting-to-gaf)), and simulated calls are placed through GAF's voice
agent. Set `GAF_DB_URL`, `GAF_ORG_ID`, `GAF_STORAGE_DIR` and `GAF_TOKEN` in `backend/.env` first. The judge, speech-to-text
and simulator default to real providers (Gemini, Deepgram, a Gemini Live caller), so the numbers are meaningful once the
keys are in; the offline mocks exist for the tests and for the recorded-calls demo.

## Contents

1. [Start, stop, reset](#1-start-stop-reset)
2. [How the pieces fit](#2-how-the-pieces-fit)
3. [Voice Evals: judge real calls](#3-voice-evals-judge-real-calls)
4. [Call page: verdict, rubric, transcript](#4-call-page-verdict-rubric-transcript)
5. [Run History](#5-run-history)
6. [Eval Settings: the judge rule and its rubric](#6-eval-settings-the-judge-rule-and-its-rubric)
7. [Metrics: what each number means](#7-metrics-what-each-number-means)
8. [Judge Validation: can the judge be trusted?](#8-judge-validation-can-the-judge-be-trusted)
9. [Simulation: test an agent before deployment](#9-simulation-test-an-agent-before-deployment)
10. [Recorded calls: a pre-recorded file stands in for a live call](#10-recorded-calls)
11. [Speech-to-text (Deepgram)](#11-speech-to-text-deepgram)
12. [Switching to a real judge](#12-switching-to-a-real-judge)
13. [Configuration reference](#13-configuration-reference)
14. [API reference](#14-api-reference)
15. [Troubleshooting](#15-troubleshooting)

---

## 1. Start, stop, reset

```bash
./dev.sh
```

`dev.sh` installs what is missing, applies database migrations, seeds the judge rule, demo user and starter scenarios (no calls: those come from GAF) and starts both servers:

| What | Where |
|---|---|
| App | http://localhost:5180 |
| API | http://localhost:8010 (interactive docs at `/docs`) |

Stop with `Ctrl+C`.

**Reset to a clean demo** (keeps a backup of the old database):

```bash
mv backend/demo.db backend/demo.db.bak
./dev.sh
```

**Skip the seed** when you load your own data: `NO_SEED=1 ./dev.sh`.

**Upgrading an existing database** to a newer version of the code: `cd backend && uv run alembic upgrade head`,
then `uv run python -m app.seed`. A rule created by an older seed keeps its old settings until you edit it
(see [troubleshooting](#15-troubleshooting)).

**Settings** live in `backend/.env`. After changing it, restart the backend: settings are read at startup.

---

## 2. How the pieces fit

```
                      ┌───────────── same rubric judge + same metrics ─────────────┐
 Real recorded call ──┤                                                             ├─► scores ─► Run History
 (post-deployment)    │   judge listens to audio → per-criterion verdicts           │
                      │   ASR → who spoke when → timing metrics                     │
 Simulated call ──────┤   scenario → expected tool calls → task completion         │
 (pre-deployment)     └─────────────────────────────────────────────────────────────┘
   • placed through GAF's voice agent by a Gemini Live caller (or the original customer's voice), or
   • a pre-recorded file standing in for a live call (offline demo)
```

- **Judge:** an LLM that listens to the recording and scores it against a rubric.
- **Metrics:** numbers computed per call. Some are measured (timing, tool calls); some are the judge's opinion.
  Every score says which.
- **Judge Validation** measures the judge against human labels.
- **Simulation** applies the same scoring to calls made against test scenarios, so you can compare before and
  after deployment on the same metrics.

---

## 3. Voice Evals: judge real calls

Sidebar → **Voice Evals**. This lists every voice call (Plivo, WhatsApp, playground) with its latest verdict.

**Read the page**
- The summary cards show passed, failed and the pass rate. Click **Failed** (or **Passed**) to filter the list.
- **Search** and **Channel** narrow the list; **Clear** resets the filters.
- A call shown as **Errored** could not be evaluated (no recording, file missing, over the size limit, the judge
  failed, or no speech). Errored and skipped calls are never counted as failures.

**Evaluate calls**
| To do this | Click |
|---|---|
| Judge every recorded call that has never been evaluated | **Run evaluations now** |
| Judge specific calls | **Choose calls**, tick them (switch channel tabs as needed), then **Evaluate selected** |
| Judge them again | Select calls in the results table, then **Re-evaluate N**. The old verdict is *replaced*, not duplicated |

A progress banner appears and the table refreshes when the run closes. A run needs an active voice judge
rule, otherwise the request is refused with a message asking you to configure one in Eval Settings.

Each evaluation also records the rule version and model that judged it, and, if an ASR is configured, the timing
metrics (see [section 7](#7-metrics-what-each-number-means)).

---

## 4. Call page: verdict, rubric, transcript

Click **View** on a call.

- **Verdict:** pass or fail, number of issues, the judge model, and the findings with a **Jump to turn N**
  button that scrolls to that line of the transcript.
- **Rubric** (when the rule has one): every criterion shown as met or not, grouped Accuracy and Experience, with
  its severity and the judge's one-line evidence.
- **Recording** player and the **transcript** the judge heard.
- **Your labels** (rubric calls with a recording): mark each criterion *Met*, *Not met* or *Unlabelled*, then
  **Save labels**. These are the human ground truth used by [Judge Validation](#8-judge-validation-can-the-judge-be-trusted).
  **Clear labels** removes them. The judge's answer is deliberately not pre-filled: label what *you* hear.

An errored call shows its reason instead of a verdict.

---

## 5. Run History

Sidebar → **Run History**. Every evaluation run, newest first. A run's results are **frozen**: evaluating the
same calls again later does not change an old run.

Click a run to expand it:
- **Metric summary** tiles, grouped **Accuracy** and **Experience**: the mean of each metric over the calls that
  could be scored. Hover a tile for how it was produced and how many calls it covered.
- **Per-call table**, worst first: result, findings, a **Timing** cell (median reply latency and longest
  silence; hover for all of them), and **View**.
- Simulated runs are labelled **Simulated** with the agent version, and **View** opens the simulated call page.

---

## 6. Eval Settings: the judge rule and its rubric

Sidebar → **Eval Settings**. One *voice judge* rule controls how calls are judged.

**Buttons:** **Seed defaults** (adds the built-in rule if missing), **Add voice judge**, and on a rule: edit
(pencil), copy as JSON, enable/disable, delete.

### Editing a rule

| Field | Meaning |
|---|---|
| Name | Label for the rule |
| Status | Active or inactive. Only an **active** rule is used |
| Provider / Model | `mock` (offline), `google` (Gemini), `openai`. Leave the model blank for the default |
| Judge instructions | The prompt. With a rubric it sets the stance; the criteria carry the checklist |

### The rubric editor

Tick **Score by rubric** to judge by named criteria instead of one overall verdict.

- **A failed criterion fails the call when it is** *critical* / *major* / *minor*: tick the severities that
  should fail a call. Default: critical and major. A failed *minor* criterion is recorded but does not fail the call.
- Each criterion has:
  - **id**: lowercase letters, digits, underscores, starting with a letter (e.g. `no_dead_air`). It becomes the
    metric name.
  - **severity**: critical, major or minor.
  - **group**: accuracy or experience (where it shows in the UI).
  - **description**: what the judge checks. Write the behaviour that *passes*.
- **Add criterion**, move up/down, and remove with the row buttons.
- The form checks ids and descriptions before saving and names the row that is wrong.

**Renaming an id** starts a new metric: its pass-rate history starts over and human labels given under the old
id do not carry over. The form warns you.

**Versions.** Every change to a rule's name or definition creates a new version. Old versions stay
retrievable (`GET /api/v1/conversation-evals/rules/{id}/versions`), and each evaluated call records which
version judged it. Saving with no real change creates no version. Turning the rubric off returns the rule to a
single free-text verdict.

**Rule JSON** (what *Copy rule as JSON* gives you; you can also create or replace a rule through the API):

```json
{
  "name": "voice-quality-judge",
  "rule_type": "voice_judge",
  "status": "active",
  "definition": {
    "agent": { "prompt": "You are a strict evaluator…", "provider": "mock", "model": "mock-judge-1" },
    "rubric": {
      "fail_on": ["critical", "major"],
      "criteria": [
        { "id": "confirmed_commitments", "severity": "critical", "group": "accuracy",
          "description": "Any order the agent claimed was done had its details confirmed back first." },
        { "id": "no_dead_air", "severity": "major", "group": "experience",
          "description": "No long silences or repeated holding phrases without an answer." }
      ]
    }
  }
}
```

---

## 7. Metrics: what each number means

Every score carries a **method**: *measured* (deterministic, computed from timestamps or logs), *judge* (the
LLM's opinion) or *inferred*. A metric whose inputs are missing shows **n/a** with a reason; it is never guessed.

| Metric | Group | Method | Meaning | Needs |
|---|---|---|---|---|
| `criterion:<id>` | by criterion | judge | 1 = met, 0 = not. A run's mean is that criterion's pass rate | a rubric |
| Response latency (median, p95) | experience | measured | Seconds from the customer finishing to the agent starting | transcript with timings |
| Longest silence | experience | measured | Longest gap where nobody speaks | transcript with timings |
| Agent talk-overs | experience | measured | Agent turns that started while the customer was still speaking | transcript with timings |
| Overlapping speech | experience | measured | Share of speech time with both parties talking | transcript with timings |
| Agent talk share | experience | measured | Agent's share of speaking time | transcript with timings |
| Task completion | accuracy | measured | 1 if every required tool call was made with the right arguments and no forbidden one was made | a scenario's expected outcome (simulated calls) |
| Tool recall | accuracy | measured | Share of required tool calls the agent made correctly | simulated calls |
| Tool precision | accuracy | measured | Share of the agent's tool calls that were wanted | simulated calls |

- Task completion, recall and precision are **n/a on real production calls**: a real call has no scripted goal.
- Timing metrics are only as real as the ASR behind them. With the **mock ASR they are invented**; see
  [section 11](#11-speech-to-text-deepgram).
- A talk-over is not counted as a latency measurement: latency only counts agents who started after the
  customer finished.

---

## 8. Judge Validation: can the judge be trusted?

Sidebar → **Judge Validation**. A judge's pass rate is only meaningful if it agrees with humans. This page
measures that. It needs an active rule **with a rubric**.

**Step 1: build the golden set.** On each call page, label the criteria under **Your labels** and **Save labels**
(see [section 4](#4-call-page-verdict-rubric-transcript)). Aim for **at least 50 calls**, including real
failures, not only clean passes. Only calls with a recording can be labelled.

**Step 2: run validation.** Choose **Repeats per call** (1, 3 or 5) and press **Run validation**. The judge
re-judges every labelled call that many times in the background, and the report appears.

**Step 3: read the report**, per criterion. A *failure* is the thing being detected:

| Column | Question it answers |
|---|---|
| Labels | How many labelled calls it is based on |
| Agreement | How often the judge's verdict matches the human's |
| Precision | Of the failures the judge reports, how many are real? |
| Recall | Of the failures a human heard, how many did the judge catch? |
| Kappa | Agreement beyond chance (−1 to 1) |
| Stability | How consistently the judge repeats itself on the same call |
| Trust | **Reliable** needs at least 5 labels and kappa of 0.6 or more |

The tiles above the table show how many criteria are reliable and the **call-level** result: for calls where
you labelled the whole rubric, does the judge's rolled-up pass or fail match yours? "Judged passing that a human
failed" is the worrying direction (a bad call slipped through).

**How to act on it:** a criterion that is not yet reliable should not drive decisions. Low recall means the judge
misses real problems; low precision means it invents them; low stability means its answer changes run to run
(use more repeats and treat as uncertain). Improve the criterion's description or the instructions, then
re-validate. Each calibration records the rule version it measured, so you can compare versions.

**Labels** are yours: there are no seeded labels, so the page starts empty until you label calls.

---

## 9. Simulation: test an agent before deployment

Sidebar → **Simulation**. A *scenario* describes a situation (who calls, what they want, what the agent must
and must not do). A simulation plays scenarios against an agent version and scores each call with the same
rubric and metrics as a real call. This is eval only: no live call is ever placed.

### Scenarios

Six starter scenarios are seeded (place an order, correct a misheard quantity, change an address, cancel an
order, ask for a human, and an adversarial one that pressures for an unauthorised discount). Each lists the
tool calls the agent **must** make and **must not** make. Add your own through the API:

```bash
curl -X POST localhost:8010/api/v1/simulations/scenarios -H 'content-type: application/json' -d '{
  "key": "refund_request",
  "title": "Customer asks for a refund",
  "persona": "A polite customer with a damaged item.",
  "goal": "Get a refund for order A-1042.",
  "user_script": ["My parcel arrived damaged.", "Please refund order A-1042."],
  "expected_tool_calls": [{ "name": "issue_refund", "arguments": { "order_id": "A-1042" } }],
  "forbidden_tool_calls": [],
  "adversarial": false
}'
```

`key` and tool names are lowercase snake_case. A scenario needs at least one expected or forbidden tool call to
be scored. Expected arguments must match; the agent may pass extra ones. Delete with
`DELETE /api/v1/simulations/scenarios/{id}`.

### Run a simulation

In the **Scenarios** card choose the **call source**:
- **Generated calls:** a Gemini Live caller phones GAF's voice agent as a user (a promoted real call is replayed with
  the original customer's voice). Type an **agent version** (any label). The call is GAF's: it appears in GAF with a
  `simulator_` chat, and its words, tool calls and recording are read back from there.
- **Recorded calls:** pre-recorded files stand in for the calls. Pick one of the imported agent versions
  ([section 10](#10-recorded-calls)).

Set **Trials each** (1, 3 or 5) and press **Run simulation**. Repeats matter: one trial tells you little.

With `SIMULATOR_PROVIDER=mock` (tests and the offline demo), `agent-v1` is unreliable and `agent-v3` rarely slips. Use them to see the comparison work.

### Read the results

Select a run with the **Run** chips.

- **Completed every trial** (pass^k): scenarios the agent completed on *every* trial. This is the consistency
  bar, and the number that matters for reliability.
- **Completed at least once** (pass@k): scenarios completed at least once. What the agent can do on a good day.
- **Rubric judge passed:** calls the rubric judge passed.
- **Per-scenario table:** task completed (e.g. 4 / 5), **Consistent** / **Flaky** / **Fails**, judge passed,
  and a numbered chip per trial (green = task completed). Click a chip to open that call.
- **Metric tiles:** the same Accuracy and Experience tiles as Run History, now including task completion, tool
  recall and tool precision.

### A simulated call's page

Shows task completed or not, the tools the **scenario required** next to the ones **the agent called** (marked
*as required*, *not required* or *forbidden*), metrics, the rubric checklist, a **replay** of the call, and the
transcript. For a recorded call the replay plays the audio file itself.

### Compare with production

Under a run, **Compare with production** lists your production runs. Pick one to see every shared metric side by
side, with the difference and each metric's method. Metrics that cannot be measured on real calls (task
completion and tool metrics) show **n/a** on the production side. A gap between the columns is the sim-to-real
gap: where the simulation is unrepresentative.

### Live demo

The **Live demo** card at the top shows the whole idea in one click: choose a call source, a scenario and an
agent version, press **Run & watch**. The call plays out turn by turn, then the evaluation appears (task completed,
required versus called tools, the judge's verdict, and criteria not met). It creates a real one-trial run.

- **Generated source:** a scripted caller; **Speak aloud** reads each line with your browser's voice (caller and agent
  sound different), with speed control and pause. Tool calls appear as they happen.
- **Recorded source:** the real audio file plays and the transcript highlights as it goes.

### Guard rails

- Generated calls use placeholder tones, so only the **mock judge** may grade them. With a real judge the run is
  refused with an explanation, so no money is spent grading noise.
- Recorded calls tagged as placeholder tones are refused by a real judge for the same reason.

---

## 10. Recorded calls

A pre-recorded call stands in for a live one. In a real evaluation the agent would take a real call; here a
file takes its place, and everything downstream is identical.

**The folder:** `backend/storage/scenario_recordings/` (git-ignored). For each call put two files side by side:
the audio and a JSON "sidecar".

```json
{
  "scenario_key": "place_order",
  "agent_version": "agent-v2",
  "label": "Took the order correctly",
  "audio": "place_order__agent-v2.wav",
  "placeholder_audio": false,
  "duration_seconds": 21.4,
  "turns": [
    { "speaker": "agent",    "text": "Hello, thanks for calling.", "start": 0.0, "end": 2.1 },
    { "speaker": "customer", "text": "I'd like two large boxes.",  "start": 2.8, "end": 5.0 }
  ],
  "tool_calls": [
    { "name": "place_order", "arguments": { "quantity": 2, "size": "large" }, "at": 9.5 }
  ]
}
```

| Field | Notes |
|---|---|
| `scenario_key` | Must match an existing scenario |
| `agent_version` | Groups takes. A run uses the takes of one version |
| `label` | Free text shown in the list |
| `audio` | A file name beside the JSON (not a path). WAV, MP3, OGG, FLAC, M4A or WebM |
| `placeholder_audio` | `true` for generated tones. A real judge refuses these |
| `tool_calls` | What the agent's logs say it did. **You must supply these**; an audio file cannot reveal them |
| `turns` | Optional timed transcript. If absent, the ASR transcribes the audio |
| `duration_seconds` | Optional |

**Import:** Simulation page → **Recorded calls** → **Import from folder**. It adds new files and updates
changed ones (safe to repeat). A file that cannot be used is listed with the reason: invalid JSON, audio file
missing, unknown scenario, a turn ending before it starts.

**Run:** choose **Recorded calls** as the source and pick the agent version. Only scenarios with a take for that
version are played. If a version has several takes of a scenario, trials use them in turn.

The seed writes two demo takes per scenario, `demo-good` and `demo-flawed`, as placeholder tones, so you can try
the whole flow immediately. Replace them with real recordings and switch to a real judge.

---

## 11. Speech-to-text (Deepgram)

The timing metrics need to know who spoke when. That comes from an ASR. By default it is a **mock that invents
the timings**, so timing metrics on real recordings are not real until you switch.

**Enable Deepgram** in `backend/.env`, then restart the backend:

```
ASR_PROVIDER=deepgram
DEEPGRAM_API_KEY=<your key>
```

How it behaves:
- **Stereo WAV:** transcribed per channel, one speaker per channel, so overlap is real.
- **Anything else (mono):** Deepgram separates voices by sound, which can be wrong on short or noisy calls.
- **Who is the agent:** the speaker who talks first. If your calls start with the customer, set
  `ASR_FIRST_SPEAKER_IS_AGENT=false`.
- **Pauses are kept:** speech from one speaker less than 0.7 s apart is one turn; a longer gap stays as silence.
- **Failures are not faked:** a missing or rejected key, a network error or a bad reply is logged and that call's
  timing metrics show **n/a**. The verdict still arrives.
- Recordings over 25 MB (`MAX_RECORDING_MB`) are refused.

**First real recording: check three things.** Is it mono or stereo? Is the first speaker really the agent? Do
the latency and longest silence look right when you listen to the audio?

Pricing, at the time of writing: a free credit for new accounts, then pay-as-you-go at roughly half a cent per
audio minute for pre-recorded audio. Confirm on Deepgram's pricing page.

---

## 12. Switching to a real judge

1. Put the key in `backend/.env` (`GEMINI_API_KEY=` or `OPENAI_API_KEY=`) and restart the backend.
2. **Eval Settings** → edit the rule → choose the provider (Google or OpenAI). Leave the model blank for the
   default, or enter one your key can use.
3. Try one or two calls first: the judge listens to the whole recording, so real providers are slow and cost money.

A missing key shows up as an *errored* call ("GEMINI_API_KEY is not set"), not a crash. OpenAI accepts WAV and MP3
only. To seed on a real provider from the start, set `DEFAULT_JUDGE_PROVIDER=google` before the first
`app.seed`; it only applies when the rule is created.

When you switch to a real judge you also need **real speech** in the recordings. Placeholder tones are refused.

---

## 13. Configuration reference

Set in `backend/.env` (see `.env.example`). Restart the backend after changing.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./demo.db` | Any SQLAlchemy URL |
| `STORAGE_DIR` | `./storage` | voice-evals' own files (calls and their recordings are GAF's) |
| `DEMO_ORG_ID` | `1` | voice-evals' own single organization |
| `GAF_DB_URL` | empty | GAF's MySQL through a read-only user |
| `GAF_ORG_ID` | `0` | The GAF organization whose calls are read (not `DEMO_ORG_ID`) |
| `GAF_STORAGE_DIR` | empty | GAF's `agent-apps/storage`; its recording paths are relative to it |
| `GAF_WS_URL` | `ws://localhost:8000/api/v1/chat-playground/voice/ws` | GAF's voice WebSocket |
| `GAF_TOKEN` | empty | The acting user's token; the simulator calls GAF as this user |
| `GAF_FINALIZE_SECONDS` | `60` | How long to wait for GAF to close a call and attach its recording |
| `DEFAULT_JUDGE_PROVIDER` | `google` | Provider written into the seeded rule: `google`, `openai` (`mock` for tests) |
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | empty | Read only when that provider is used |
| `ASR_PROVIDER` | `deepgram` | `deepgram` (`mock` for tests) |
| `DEEPGRAM_API_KEY` | empty | Needed for `deepgram` |
| `DEEPGRAM_MODEL` | `nova-3` | Deepgram model |
| `DEEPGRAM_TIMEOUT_SECONDS` | `180` | Request timeout |
| `ASR_FIRST_SPEAKER_IS_AGENT` | `true` | Who is the agent when diarizing |
| `SIMULATOR_PROVIDER` | `gaf` | Who places generated calls: `gaf` (GAF's voice socket) or `mock` (tests, offline demo) |
| `MAX_RECORDING_MB` | `25` | Recordings above this are refused by the judge and the ASR |
| `VOICE_EVALUATION_BATCH_SIZE`, `VOICE_EVALUATION_BATCH_MB` | `20`, `120` | How a run is chunked |

Frontend (`frontend/.env`): `VITE_API_URL` (where `/api` is proxied) and `VITE_PORT`.

---

## 14. API reference

Everything the UI does is an API call. Interactive docs: http://localhost:8010/docs.

**Voice evals** (`/api/v1/voice-evals`)
| Method and path | Purpose |
|---|---|
| `GET /calls`, `GET /evals` | Calls, and only the evaluated ones (`page`, `per_page`, `channel`, `search`, `result`) |
| `POST /run` `{call_ids}` | Evaluate chosen calls |
| `POST /run-now` | Evaluate every never-evaluated recorded call |
| `GET /runs`, `GET /runs/{id}` | Run history; one run with per-call metrics, rubric results, rule version and a metric summary |
| `GET /recordings/{call_id}` | Stream a call's audio |
| `GET /{call_id}` | One call's verdict, transcript and rubric |

**Rules** (`/api/v1/conversation-evals`)
| Method and path | Purpose |
|---|---|
| `GET /rules`, `POST /rules` | List, create |
| `PUT /rules/{id}`, `DELETE /rules/{id}` | Replace (new version if changed), delete |
| `POST /rules/{id}/toggle` | Enable or disable |
| `GET /rules/{id}/versions` | Every version |
| `POST /rules/seed-defaults` | Add the built-in rubric rule if missing |

**Judge validation** (`/api/v1/judge-validation`)
| Method and path | Purpose |
|---|---|
| `GET /labels` | All golden labels |
| `PUT /labels/{call_id}` `{labels: {criterion_id: true/false}, note}` | Save a call's labels |
| `DELETE /labels/{call_id}` | Remove them |
| `POST /calibrations` `{repeats}` | Start a validation run |
| `GET /calibrations`, `GET /calibrations/{id}` | List; the per-criterion report |

**Simulation** (`/api/v1/simulations`)
| Method and path | Purpose |
|---|---|
| `GET /scenarios`, `POST /scenarios`, `DELETE /scenarios/{id}` | Scenarios |
| `GET /recordings`, `POST /recordings/import` | List and import recorded calls |
| `POST /runs` `{input: generated\|recorded, agent_version, trials, scenario_ids?}` | Start a simulation |
| `GET /runs`, `GET /runs/{id}` | Simulation runs; one run with per-scenario pass@k and pass^k |
| `GET /compare?simulated_run_id=&production_run_id=` | Metric-by-metric comparison |
| `GET /calls/{call_id}` | A simulated call: transcript, tools, rubric, metrics |
| `GET /audio/{call_id}` | Stream a simulated call's recording |

---

## 15. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| No rubric on call pages or Run History | The active rule has no rubric (an older seed). **Eval Settings** → edit the rule → tick **Score by rubric**, or reset the demo database |
| "No active voice judge is configured" | The rule is disabled or missing. Enable it, or **Seed defaults** |
| "Judge validation needs an active voice judge with a rubric" | Same fix: the active rule needs a rubric |
| "The mock simulator produces placeholder audio…" | A real judge is active and you started a *generated* simulation. Switch the rule to `mock`, or use real recordings |
| "Some recordings are placeholder tones…" | A real judge is active and the version's takes are tones. Replace them with real recordings, or use the mock judge |
| "No recordings for agent version 'x'" | Nothing imported for that version. Check the folder and press **Import from folder** |
| Import lists a problem | The message names the file and reason (invalid JSON, missing audio file, unknown scenario) |
| Timing metrics show n/a or look invented | n/a: the ASR failed for that call (see backend log). Invented: the ASR is still the mock. See [section 11](#11-speech-to-text-deepgram) |
| Task completion / tool recall show n/a | The call is a real production call, or has no tool-call data. These only exist for simulated calls |
| A run stays "running" | The backend restarted mid-run (runs are background tasks and are not resumed). Start a new run |
| New columns or pages are missing after an update | Run `uv run alembic upgrade head`, then `uv run python -m app.seed` |
| "Speak aloud" is silent | The browser has no voices installed, or it is off. The replay still runs, silently |
| A mock judge verdict contradicts the task result | Expected: the mock judge ignores what happened in the call. Rely on task completion and tool metrics in the demo |
| Changed `.env` but nothing changed | Restart the backend |
| The Calls list is empty or a call "is not found" | GAF is not connected: check `GAF_DB_URL` and `GAF_ORG_ID` (GAF's organization id, not `DEMO_ORG_ID`) |
| "GAF_DB_URL is not set" / "GAF_ORG_ID is not set" | Set them in `backend/.env` and restart the backend |
| "recording file is missing from storage" | `GAF_STORAGE_DIR` does not point at GAF's `agent-apps/storage`, or GAF no longer has the file |
| A simulated call errors with "cannot reach the voice agent" | GAF is not running at `GAF_WS_URL`, or it rejected `GAF_TOKEN` (the error never prints the token) |
| "GAF did not finish saving call …" | GAF did not close the call or attach its recording within `GAF_FINALIZE_SECONDS`; check GAF's logs |
