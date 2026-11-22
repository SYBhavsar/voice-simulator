# Voice Test Automation: What We Want to Build

Status: **partly built.** Test runs, comparison and gate, tool mocking, concurrency and spend cap, promotion of
production failures, per-scenario conditions, voice characters and strict replay (of the customer's timing) are
implemented with integration tests (section 10 lists what is built, what differs from this proposal, and what is
not built).

## 1. Purpose

Automate *running* voice-agent tests: what to call, how, under which conditions, and how runs compare.
It does **not** define what "good" means. Scoring stays in the existing eval system (rules, rubric judge,
metric registry). A test run produces calls; the existing evals score them exactly like real calls.

## 2. Existing building blocks (reused as-is)

1. Calling ecosystem (places and receives calls).
2. Call monitoring.
3. Evals (judge rules, rubric, metric registry, golden-label validation).
4. Stored recordings.

## 3. Goals

| # | Goal |
|---|---|
| G1 | Re-run past customer calls (recorded customer voice) against a new agent build. |
| G2 | Compare metrics of old call vs new call to see if the agent improved. |
| G3 | Give an agent a scenario; a separate agent plays the customer and talks to the main agent. |
| G4 | Generate real-life conditions: background noise, secondary speaker, language/tone, network latency. |
| G5 | Auto-improve the system from results. |

## 4. Core idea

```
 test case ──► execute (replay | simulate) ──► call row (tagged) ──► existing eval runner ──► results
                      ▲                                                                        │
              condition injection (G4)                                          compare runs ◄─┘
                                                                                      │
                                                                         gate / improvement loop
```

A call created by a test run carries: `test_run_id`, `case_id`, `build_version`, `condition`, `repeat_index`.
Calls without a `test_run_id` (real production calls) are untouched.

## 5. Components

1. **Test case sources**
   - Recorded customer call, with two replay modes (both supported, chosen per case):
     - **Strict replay:** play the customer's original audio on its original timing. The run records
       where the new agent's turns diverge from the original.
     - **Script-driven replay:** extract the customer's turns/intents and have the simulator re-say them
       in reaction to the new agent.
   - Scenario: persona, goal, constraints, scripted traps.
   - Production failure promoted to a regression case.
   - Synthetic variants of one scenario.
2. **Customer simulator (G3)**: persona LLM + TTS + voice profile. Behaviors: interrupts, silence,
   changes mind, goes off-topic, speaks fast. Ends on goal reached, max turns, or stuck.
3. **Condition injection (G4)**
   - Audio: background noise, second speaker, accent/tone, volume, telephony codec.
   - Network: latency, jitter, packet loss.
   - Condition matrix with a severity ladder (clean to harsh).
4. **Execution engine**: target adapter (real telephony or direct audio path), parallelism and
   concurrency limits, N repeats per case, pinned build (prompt/model/config), seeded randomness
   for reproducibility, load runs.
5. **Run comparison (G2)**: baseline vs candidate over the same cases and conditions, regression
   and improvement flags, trend across builds, gate verdict.
6. **Triggers**: CI on prompt/model change, nightly full matrix, canary replay of recent production
   calls before rollout.
7. **Auto-improve (G5)**: cluster failures, suggest a patch, re-run failing + golden sets, accept only
   if the target improves with no golden regression, human approves. Suggest-only until the judge is
   validated on real human labels.
8. **Test management**: suites and tags (smoke, regression, adversarial), scenario x condition coverage
   map, quarantine for flaky cases, per-run artifacts (audio, transcript, timeline).

## 5a. Borrowed features (from prior art research)

Scope is deliberately limited to these six. Load testing = concurrent calls; scenario generation = suite generation.

1. **Concurrent calls** (Hamming): N parallel calls with a concurrency cap and queue; per-call seed for
   reproducibility. A load run is the same engine with a higher cap, measuring capacity.
2. **Voice characters** (Hamming): reusable library of voice id + persona prompt + speaking style.
   Scenarios reference a character, so one scenario runs across many characters.
3. **Production failure to test case** (Hamming): "promote to test case" on a failed real call. Extracts
   customer turns for audio replay and optionally derives a scenario; keeps a link to the source call.
4. **Environment and behavior variables** (Bluejay):
   - Environment: noise type/level, second speaker, codec, latency, packet loss.
   - Behavior: interrupts, silence, speed, emotion, changes mind, off-topic.
   - Each has a severity ladder; a matrix expands combinations into runs. Start with ~10-15 variables
     that can be injected and verified.
5. **Tool mocking** (Retell, Vapi): canned responses for agent tool/function calls so tests never create
   real orders or bookings. Unmocked tools are blocked in test runs, not passed through.
6. **Test suite generation** (Cekura, Bluejay; built last): generate scenarios from the agent prompt,
   knowledge base and clustered production failures, then vary across characters and variables. Generated
   cases need human approval before joining a suite.

## 6. Out of scope

What the evals measure (accuracy, tone, compliance, latency metrics, hallucination, etc.) lives in the
eval system and is extended there, not here.

## 7. Open constraints

- Judge, ASR and audio are still mocked in the demo; real numbers need real keys and recordings.
- Fully automatic deploy from the improvement loop is deferred.
- Comparing runs scored by different judge rule versions is rejected by default (override allowed).

## 8. Build order

1. Test run model + comparison over existing eval results.
2. Replay engine (G1), with tool mocking and concurrent execution.
3. Production failure promotion to test case.
4. Condition injection: environment and behavior variables (G4).
5. Customer simulator with voice characters (G3).
6. Gating and triggers (CI, nightly, canary).
7. Suggest-only improvement loop (G5).
8. Test suite generation.

## 9. Proposed integration tests, step 1 (pytest, API-level)

**Test runs**
1. Creating a test run with a case set and build label returns a `run_id`, status `pending`.
2. Each executed case yields a call row tagged `test_run_id`, `case_id`, `build_version`, stored where evals read.
3. The existing eval runner scores these calls unchanged.
4. Real calls (no `test_run_id`) and existing eval listings/runs behave as before.
5. Run status becomes `completed` only after all its calls are evaluated.

**Comparison**
6. Baseline vs candidate over the same cases returns per-case pass/fail and metric deltas.
7. Cases in only one run are listed as unmatched.
8. Pass to fail is flagged a regression; fail to pass an improvement.
9. Summary has pass-rate delta and per-metric delta from the metric registry.
10. Runs scored with different judge rule versions are rejected (or warned) unless overridden.
11. With N repeats, comparison uses pass rate across repeats, not one sample.

**Gate**
12. A threshold (e.g. no regressions and pass rate >= X%) yields a pass/fail verdict for the candidate.

**Replay modes (step 2)**
17. A strict-replay case plays the original customer audio and flags the turns where the agent diverged.
18. A script-driven case runs the same recorded case through the simulator and produces a tagged call.
19. The replay mode is stored on the case and reported on the resulting call.

**Tool mocking (step 2)**
13. A mocked tool call returns the canned response and the real tool is never invoked.
14. An unmocked tool call in a test run is blocked and the call is marked errored, not passed through.

**Concurrency (step 2)**
15. A run of N cases with a cap of C never has more than C calls active at once, and all N complete.

**Promotion (step 3)**
16. Promoting a failed real call creates a replayable case linked to its source call; the source call is unchanged.

## 10. Implementation status

A test run is a simulation run: build label = `agent_version`, case = scenario, repeat = trial. Tests live in
`backend/tests/` (`test_build_comparison_api.py`, `test_tool_mocking_api.py`, `test_concurrency_spend_api.py`,
`test_promote_call_api.py`, `test_conditions_api.py`, `test_scenario_edit_api.py`, `test_characters_api.py`,
`test_strict_replay_api.py`, `test_suites_api.py`, `test_human_review_api.py`, `test_generated_drafts_api.py`,
`test_build_snapshots_api.py`, `test_mkv_recordings_api.py`). The Simulate screens are a four-stage test bench
(Cases, Run, Review, Compare) plus a call log, laid out to match the design artifact.

**Built**

| Item | Where |
|---|---|
| Test run, call tagging (`run_id`, `case_id`, `build_version`, `repeat_index`) | `POST /simulations/runs`, call detail |
| Run comparison, regression and improvement flags, unmatched cases, metric deltas with units, judge-rule-version check with override, release gate | `GET /simulations/compare-builds`; Compare stage |
| Flaky-case quarantine (left out of the gate, still shown) | `POST /simulations/scenarios/{id}/quarantine` |
| Tool mocking: canned responses, unmocked tools blocked and the call errored, `lookup_account` mocked by default | `app/simulation/tools.py` |
| Concurrent calls (1 to 10), spend cap that is never exceeded, estimate with cost range and time | run options, `GET /simulations/estimate` |
| Production failure to test case, linked to its source call, scored by the rubric judge alone; also keeps when the customer spoke, when the speech-to-text hears every customer turn | `POST /voice-evals/calls/{id}/promote` |
| Voice characters: a fixed library of six, one per case, changing the mock caller's pauses and pace | `GET /simulations/characters`; `character` on a case |
| Strict replay of the customer's timing: the customer speaks when they did in the recording, caller behaviors are ignored, and talk-overs and late agent replies are reported on the call. A recording without usable timing replays from its script and the response says why | `replay_mode` on a case; `divergences` on call detail; `app/simulation/strict.py` |
| Conditions per scenario: noise, second speaker, audio quality (with dropped frames), latency, jitter, and four caller behaviors, each level measured and reported on the call | `app/simulation/conditions.py` |
| Case editor: edit conditions, mocked tools, character, replay mode and tags | `PATCH /simulations/scenarios/{id}`; Cases stage |
| Suites and tags: a case carries tags; smoke, regression, adversarial and promoted are built-in suites (adversarial and promoted are derived); a run or estimate can take a whole suite | `GET /simulations/suites`; `tags` on a case; `suite` on `POST /simulations/runs` |
| Human review: agree with or overrule a scored call, with a reason and a note; the comparison and gate can use those decisions (`use_human`, default on) | `PUT` and `DELETE /simulations/calls/{id}/review`; Review stage |
| Generated draft cases from an agent prompt, a knowledge-base text or a description. The generator is a deterministic template mock behind `GENERATOR_PROVIDER`; drafts never run until approved | `POST /simulations/drafts/generate`, `GET /drafts`, `POST /drafts/{id}/approve`, `POST /drafts/approve`, `DELETE /drafts/{id}`; Add cases panel |
| Pinned build snapshots: a build's prompt, model and settings, copied onto each run, with a prompt diff in the comparison | `PUT /simulations/builds/{version}`, `GET /builds`; `changes` in `compare-builds`; Run setup and Compare |
| Matroska (.mkv) recordings, the format of real call dumps, are unwrapped to a cached FLAC (a WAV for OpenAI) for the judges, the speech-to-text and the browser; originals are never touched | `app/audio.py`, `storage.resolve_audio`; copies in `storage/converted/` |

**Changed from this proposal on purpose**

- Conditions and the customer are set per scenario, not per run, so there is no condition matrix.
- No per-case pass criteria: the evals decide. Promoted cases have no tool expectations.
- No per-call seed input; randomness is seeded from agent version, scenario and trial, so repeats are identical.
- Cost per call is one configured figure (`SIM_COST_PER_CALL`), since the demo has no real spend.

**Not built**

- Replaying the customer's own audio (G1). The recording is one mixed track, so strict replay reproduces timing only.
- A real customer simulator: persona LLM and TTS voices (G3). The simulator is a deterministic mock, and characters change pacing only.
- Execution targets (telephony, WebSocket, WebRTC). Conditions are injected on generated tone audio only; their effect on a real agent is untested.
- Triggers (CI, nightly, canary), coverage map, auto-improve (G5), customer stop rules: skipped on purpose as not needed for now (see `TODO.md`).
- A real generator for draft cases (an LLM), instead of the template mock.
- Text vs voice mode, simulator validation, red-team and load suites.
- Real judge, speech-to-text and customer: everything still runs on mocks until keys and real recordings are supplied. A sample of real calls from the local MySQL has been imported into a separate SQLite file and the pipeline runs on it, but with the mock judge every call gets the same scripted transcript.
