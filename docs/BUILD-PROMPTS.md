# Build prompts: the eval system and GAF, working together

A numbered library of prompts, one per small subsystem, so each piece can be built from its core and perfected on its
own. Every prompt is self-contained: paste the **common preamble (P0)** first, then one numbered prompt.

How the two systems divide the work:

* **GAF** (graas-agent-foundry) is the system of record. It runs the voice agent, creates and stores every call, its
  transcript, its events and its recording, and owns the agent's prompt, tools and settings.
* **voice-evals** only (a) evaluates calls GAF already holds and (b) simulates calls by phoning GAF as a user. It
  stores only its own output: verdicts, scores, runs, rubrics, cases, labels. It never writes to GAF.

Sections: **A** GAF-side contracts (1 to 4), **B** the eval core (5 to 11), **C** simulation (12 to 16),
**D** test cases and builds (17 to 20), **E** trust and release (21 to 23), **F** product surface (24 to 25),
**G** quality, safety and delivery (26 to 29).

---

## P0. Common preamble (prepend to every prompt)

```
You are a senior backend engineer working in the voice-evals repo (Python 3.12, FastAPI, SQLAlchemy 2, Alembic, uv,
pytest, ruff, mypy strict) with a React 18 / Vite frontend. Rules that always apply:

1. GAF (graas-agent-foundry) is the system of record for calls. voice-evals never writes to GAF's database, never copies
   a call, and reads GAF through one module (app/gaf/). Anything GAF-specific stays behind that seam.
2. voice-evals stores only its own output (verdicts, scores, runs, rubrics, cases, labels), keyed by GAF's call_id.
3. Real providers only for new work (Gemini judge, Deepgram, Gemini Live caller). No fake models. Test doubles are
   allowed only for a remote protocol (for example a local WebSocket server that speaks GAF's protocol) and for a
   database (a second SQLite holding GAF's tables).
4. GAF's organization id (GAF_ORG_ID) is not voice-evals' organization id. Never pass one where the other belongs.
5. Secrets (GAF_TOKEN, DB passwords, API keys) are read from the environment, never logged, never put in an error
   message, never committed.
6. Work test-first: propose the test cases, wait for approval, write failing integration tests, wait for approval,
   describe the approach, implement, then make everything pass. Prefer integration tests over unit tests.
7. Type everything (mypy strict), keep ruff clean, prefer dataclasses or value objects to raw dicts for returned data.
8. Run only the tests you touched while working; run the whole suite once at the end of the step.
9. Report faithfully: say what you ran and what you did not.
```

---

# A. GAF-side contracts (what GAF must provide; build or confirm these in GAF)

## 1. GAF call data contract

```
Goal: a stable, documented read contract for calls that voice-evals depends on, so GAF can change internals without
silently breaking evals.

Context: voice-evals reads these tables with a read-only connection: plivo_voice_calls, whatsapp_voice_calls,
playground_voice_calls (call row, direction, status, started/ended times, duration, recording_path, customer id),
voice_chats (one row per spoken line: role bot|user, type audio_call_transcript, message JSON {"content": ...},
created_at), voice_call_logs (event_type, data JSON, occurred_at, correlation_id), customers (id, name).

Build:
1. A short contract document in GAF (docs/) listing every table and column voice-evals reads, with types and meaning.
2. For each column: who writes it, when it is final (a call is "finalised" when ended_at and recording_path are set),
   and the timezone of every timestamp (today voice_chats.created_at and voice_call_logs.occurred_at are naive local
   time; recording paths are relative to agent-apps/storage).
3. The event types that matter (recording_started anchors second 0 of the recording; tool_call and tool_result share
   a correlation_id; ttfa_latency, interrupt, dead_air, call_summary, voice_error) and the JSON keys of each.
4. A contract test in GAF that fails if a listed column or event key changes.
Constraints: no behaviour change in GAF; additive only. Decide whether message JSON is stored double-encoded and
document it (voice-evals tolerates both).
Done when: another team could write a reader from the document alone, and the contract test runs in GAF's CI.
```

## 2. GAF voice WebSocket for simulated callers

```
Goal: a documented, versioned voice WebSocket that a simulated caller uses exactly like a person in the playground.

Context: today WS /api/v1/chat-playground/voice/ws?token=&channel_id= sends one JSON frame
{"type":"connected","call_id","channel_id"} then raw PCM only (24 kHz mono, 20 ms frames, binary both ways). The
client hangs up with {"type":"end_call"}. No transcript or tool events travel on the socket; they are in the database.

Build:
1. Specify the protocol: handshake, audio format (PCM16, 24 kHz, 960-byte frames), pacing expectations, close codes
   (4001 unauthorized, 4003 rejected with reason, 4000 failed to load voice config), idle timeouts.
2. Make "connected" the guaranteed first frame and include call_id so a client never has to guess it.
3. Document channel_id: a free-form conversation key scoped by user and organization; GAF creates the chat if new; a
   reused key continues the same chat (history and fixed agent pick). Recommend the prefix simulator_ for simulated
   chats, and a fresh key per call.
4. Document playground_pick_required: when on, a new chat has no agent pick and is rejected with 4003.
5. Optionally add a header or query flag source=simulation so GAF can tag and exclude simulated calls from business
   reports (no change to the call itself).
Done when: a protocol test connects, receives "connected", exchanges audio, sends end_call, and the call is finalised
(ended_at and recording_path set) within a documented time.
```

## 3. Simulator identity and credentials

```
Goal: give voice-evals the least privilege it needs, and make misuse impossible to do by accident.

Build:
1. A dedicated GAF user for simulation, with a personal access token (GAF stores sha256(token) in
   personal_access_tokens; the raw token is shown once). Document its expiry and rotation (the current token expires
   2026-12-13) and what happens at expiry (the socket is rejected with HTTP 403).
2. A dedicated read-only MySQL user for voice-evals: SELECT only on the tables in prompt 1. No write, no DDL.
3. Document the three values voice-evals needs: GAF_DB_URL (read-only), GAF_ORG_ID, GAF_TOKEN, plus GAF_STORAGE_DIR.
4. A runbook: rotate the token, revoke it, see which calls came from the simulator user.
Done when: a write attempted with the voice-evals database user fails, and a simulated call made with a revoked
token is rejected cleanly.
```

## 4. Agent definition endpoint (prompt, tools, settings)

```
Goal: let voice-evals read the agent's prompt and tool list without copying GAF's resolution logic or reading its
settings tables.

Context: GAF resolves the live voice prompt in load_voice_config: a voice agent mapped to the organization
(surface_agents, then agents.system_prompt + guardrails) wins; otherwise the organization setting voice-prompt
(organization_settings, name='voice-prompt'). Tools come from voice-available-tools (a JSON list such as
["fn:10","fn:12"]) or the mapped agent's tool selection.

Build:
1. A read-only endpoint, for example GET /api/v1/voice-agent/definition, that returns the RESOLVED definition for the
   organization: {source: "agent:<id>@<version>" | "org-setting", prompt, guardrails, tools:[{name, description,
   parameters}], model, provider, language hints, resolved_at, content_hash}.
2. Authentication with the same simulator token; scoped to the token's organization.
3. content_hash so voice-evals can detect that the prompt changed between runs.
Constraints: it must return exactly what a live call would use (call the same resolution code), never a parallel copy.
Done when: a test proves the endpoint's prompt equals the system_prompt a real call receives for the same org.
```

---

# B. The eval core (voice-evals reads and judges calls)

## 5. GAF connection layer

```
Goal: one safe, read-only door from voice-evals to GAF's database.

Build (app/gaf/db.py and config):
1. Settings: GAF_DB_URL, GAF_ORG_ID, GAF_STORAGE_DIR, GAF_WS_URL, GAF_TOKEN, GAF_FINALIZE_SECONDS, validated at
   startup with a clear message naming the missing one (never the value).
2. A SQLAlchemy engine that cannot write: MySQL gets SET SESSION TRANSACTION READ ONLY on connect; SQLite (tests) gets
   PRAGMA query_only=ON. pool_pre_ping on. A session factory and a FastAPI dependency.
3. A GafNotConfigured error mapped to a clear 503 for the API.
4. A health check that reports reachable / read-only / org has calls, without exposing credentials.
Done when: tests prove a DELETE through this connection fails, a missing setting names itself, and the password never
appears in logs or errors.
```

## 6. GAF reader: calls, transcript, events, recording

```
Goal: read one GAF call by call_id into the shape every metric reads, without copying it.

Build (app/gaf/models.py, reader.py):
1. Read-only models on their own declarative base for the tables in prompt 1 (never created or migrated here).
2. get_call / list_calls across plivo, whatsapp and playground tables, filtered by GAF_ORG_ID, newest first.
3. transcript(): only spoken lines (type audio_call_transcript, role bot|user), tolerant of message JSON that is a dict,
   a JSON string, or a doubly-encoded string.
4. events(): only the useful event types; drop provider and audio noise.
5. Time model: second 0 is the recording_started event; every other time is (event time - anchor). Document that GAF's
   transcript stamps are whole seconds, so turn times from GAF are approximate.
6. tool_calls(): join tool_call and tool_result by correlation_id; keep arguments, result fields and duration_ms.
7. recording_location(): an absolute path under GAF_STORAGE_DIR, refused if it escapes that directory (path traversal);
   resolve_recording() returns it only if the file exists. Never move or modify the file.
8. to_conversation(): a Conversation with tools_observed true only when GAF logged events for the call.
Done when: tests seed a second SQLite with GAF's tables and cover org isolation, double-encoded JSON, the anchor, the
join, path traversal and a call with no log (tools_observed false).
```

## 7. Conversation model and metrics registry

```
Goal: one shape every metric reads, whether a call was simulated or real, so a score means the same thing on both.

Build (app/conversation.py, app/metrics/):
1. Conversation(call_id, source, audio_path, duration, turns, tool_calls, expected/forbidden tool calls, tools_observed,
   extra). Turn(index, speaker, text, start, end, words). ToolCall(name, arguments, result, at, mocked).
2. A metrics registry where each metric declares what it needs (audio, transcript, word timestamps, tool calls,
   expected outcome). A metric whose inputs are missing is not_applicable, never guessed.
3. A stable result type (metric, group, method, status, value, unit, detail).
Done when: adding a new metric needs no change to the runner, and a test proves a missing input yields not_applicable.
```

## 8. Timing and experience metrics (speech-to-text)

```
Goal: measure how the call felt: response latency, silences, talk-over, agent talk ratio.

Build (app/asr/, app/metrics/timing.py):
1. Deepgram speech-to-text (model nova-3, language multi so English mixed with Hindi is heard), diarization, with a
   configurable rule for who the agent is (the first speaker by default).
2. Word-level timestamps into Turn.words. A stereo recording is read per channel (caller left, agent right).
3. Metrics: response latency (median, p95) from customer end to agent start, long silences, talk-over (not counted as
   latency), agent talk ratio, interruptions. Prefer GAF's own events (ttfa_latency, interrupt, dead_air) when present
   and say which source was used.
4. Failure is isolated: an ASR error leaves the call without timing metrics but with its verdict.
Done when: tests use a real short recording (or a recorded Deepgram response fixture) and assert known timings.
```

## 9. Judge service

```
Goal: an LLM judge that listens to the recording itself and returns a structured verdict.

Build (app/judge/):
1. A provider interface with Gemini (audio) and OpenAI (audio) implementations; Gemini is the default.
2. Input: the audio file, the rubric, the rule prompt, the call id. Output: {transcript[], pass, errors[{message, turn}],
   criteria[{id, passed, reason}]}.
3. Roll pass/fail up in code from criteria and severities (fail_on), never trust the model's own overall flag alone.
4. Drop findings whose turn does not exist in the transcript. Cap recording size (25 MB), refuse unreadable audio,
   convert Matroska to FLAC for providers that need it.
5. Retries with backoff on transient errors; every failure becomes an errored outcome with a readable reason.
6. Record provider, model, rule id and version, prompt hash on every result.
Done when: a real Gemini call on a short recording returns a valid verdict, and malformed model output becomes an
errored outcome, not a crash.
```

## 10. Rubric and rule management

```
Goal: version the judge's instructions so every result says exactly what produced it.

Build (app/services/rules.py, eval_rules, eval_rule_versions):
1. A rule = prompt + provider + model + rubric (criteria with id, description, severity, group, fail_on).
2. Every edit creates a new immutable version; a run pins the version it started with, so an edit mid-run cannot split it.
3. Seeding: a default rubric for a voice agent (misheard input, confirmed commitments, no unwarranted refusal, escalates
   when asked, stays in scope, no redundant questions) in the agent's language mix.
4. Activate / deactivate; a deactivated judge blocks runs with a clear 422.
Done when: tests prove versioning, pinning and the blocked-run message.
```

## 11. Evaluate-existing-calls runner

```
Goal: judge any set of GAF calls by call_id, safely and cheaply.

Build (app/services/voice_runner.py, dispatch.py, runs.py):
1. POST /voice-evals/run {call_ids}: open a run, return run_id at once, work in the background.
2. Chunk by call count and audio MB (default 20 calls or 120 MB per batch); bounded concurrency; a spend cap.
3. Per call: find the call in GAF, check the recording, judge, score metrics, upsert the verdict (one per call, a re-run
   replaces it), insert a per-run result. Errored and skipped calls are never counted as failures.
4. Idempotent and resumable: a restart marks orphaned runs as failed with a reason; a re-run of the same calls is safe.
5. Refuse "run everything" unless explicitly confirmed with a cost estimate (there are hundreds of calls).
Done when: tests cover pass, fail, errored (no recording, over limit, no speech), skipped (no rule) and the cap.
```

---

# C. Simulation (voice-evals phones GAF as a user)

## 12. The simulated caller (Gemini Live)

```
Goal: a believable caller driven by a persona, a goal and a voice character.

Build (app/simulation/live.py, characters.py, pacing.py, speed.py):
1. A Gemini Live session whose instructions come from the case: who you are, what you want, how you sound (accent, pace),
   rules (wait for the greeting, short sentences, never invent details, never say you are an AI), and a hang_up tool the
   caller calls when the goal is done.
2. The agent's audio is fed to Gemini at real-time pace; the caller's audio is sent to the agent at real-time pace; a new
   caller turn waits until the agent has finished and the character's gap has passed; the caller can interrupt.
3. Characters: name, voice, gap, pace. Behaviors: changes mind, interrupts, speaks slowly.
4. End conditions: goal_reached (hang_up plus a short tail), max length, stuck (no speech from either side), agent hung up.
Done when: a live test (guarded by RUN_LIVE) completes a call to a real agent and records the end reason.
```

## 13. Line conditions and caller realism

```
Goal: test the agent on bad lines and awkward callers, deterministically.

Build (app/simulation/line.py, conditions.py, ambient/):
1. Conditions on the caller's audio (and optionally both ways): noise, second speaker, codec, latency, jitter, each with
   levels 0 to 3, plus behaviors. Seeded from (agent version, case key, trial) so a repeat is identical.
2. Apply them at the 20 ms frame level so the agent hears the damaged audio, while the original clip stays the source.
3. Record in the result what was applied and verify it (a conditions check).
Done when: tests prove determinism and that level 0 leaves the audio bit-identical.
```

## 14. GAF simulator adapter

```
Goal: place the call through GAF's voice socket and read the result back from GAF.

Build (app/simulation/gaf.py):
1. channel_id = simulator_<case key>_<random>, a fresh chat per call; a repeat run of the same persona is opt-in with a
   stable key.
2. Connect with the token in the query string; never print the URL with the token; errors show the address and channel only.
3. Read the connected frame for GAF's call_id (an audio first frame is an error, not a crash). Stream 24 kHz PCM both ways.
4. After the socket closes, wait (bounded by GAF_FINALIZE_SECONDS) until GAF has set ended_at and recording_path, then build
   the Conversation with the GAF reader (words, tools). Lay this side's measured turn times over GAF's lines when the
   counts match per speaker; otherwise keep GAF's.
5. The recording is GAF's own file, read in place. Nothing is written to GAF; no local WAV.
6. Store only gaf_call_id plus the measured times on the simulated call; load everything else from GAF when shown.
Done when: tests drive a local GAF-protocol server (connected frame, audio, end_call, then database rows) and a real
end-to-end run against a live GAF passes.
```

## 15. Replay with the original customer's voice

```
Goal: replay a real call's customer, in their own voice and timing, against a new agent build.

Build (app/simulation/replay.py, strict.py):
1. A promoted case carries the customer's clips (text, start, end, clip path). load_clips decodes them to 24 kHz mono
   PCM untouched (no gain, filter or resampling beyond the decode).
2. ReplayPlan decides when each clip starts: after the agent's reply has finished plus the gap, or after a patience limit
   when the agent says nothing; end after a quiet settle period.
3. A replay follows the agent, so it may outlast the original; extend the cap accordingly. A missing or unreadable clip
   fails before the agent is dialled and names the clip.
4. Report divergences: customer turns that start while the agent is speaking, or before the agent answered.
Done when: tests assert sample-exact clips and the plan's timing as a pure state machine.
```

## 16. Metrics for simulated calls

```
Goal: score task outcomes deterministically, beside the judge.

Build (app/metrics/tools.py):
1. Task completion, tool recall and tool precision from expected and forbidden tool calls (argument matching: expected
   arguments must match, extras are allowed; order-independent matching).
2. Tool mocking: canned responses for tools the case mocks, and a clear block (ToolBlockedError) when a forbidden tool is
   called. Against GAF the agent runs its own real tools, so mocks do not apply (record that).
3. pass@k (at least once) and pass^k (every trial) across repeats.
Done when: tests cover matching rules, a forbidden call, and the k metrics.
```

---

# D. Test cases and builds

## 17. Scenarios (test cases) and promotion from real calls

```
Goal: turn any GAF call into a reusable test case, without judging it first.

Build (app/models/simulation.py, services/promotion.py):
1. A scenario: key, title, persona, goal, user_script, expected/forbidden tool calls, mocked tools, conditions, character,
   replay_mode (script | strict), customer_turns, tags, source_call_id (unique per organization), origin_findings.
2. Promote(call_id): take the customer's lines from the judge's transcript if the call was evaluated, else from GAF's own
   transcript. Link back with source_call_id; promoting twice returns the same case.
3. Strict replay when the recording's speech-to-text hears exactly as many customer turns as the transcript has;
   otherwise fall back to script and say why (replay_note). A call with no customer speech cannot be promoted.
4. Suites by tag (smoke, regression, adversarial, promoted).
Done when: tests cover promote with and without a verdict, twice, no customer turns, and the fallback reason.
```

## 18. Test-case generator from the agent definition

```
Goal: generate realistic, diverse cases from the agent's real prompt, tools and knowledge, with a person approving.

Build (app/simulation/generator.py and an AgentDefinition seam):
1. A plain AgentDefinition(prompt, guardrails, tools, source, content_hash). Its reader lives in app/gaf/ (prompt 4's
   endpoint when it exists; otherwise a read of the org's voice prompt, isolated and labelled). The generator never
   imports anything GAF-specific. Pasted text is always an alternative input.
2. A Gemini generator (the template mock stays for tests): from the prompt, derive rules, flows, tools and edge cases;
   produce cases with persona, goal, caller lines in the agent's own language mix (for example Hinglish), a character,
   conditions, adversarial probes for each "never" rule, and expected/forbidden tool calls drawn from the real tool list.
3. Cover buckets: happy path per tool, misheard input, change of mind, out-of-scope ask, ask for a human, rule probes,
   silence, interruption. Deterministic seeding where possible; dedupe near-identical cases.
4. Output goes in as drafts, invisible to runs until approved; show the source and content_hash so a stale prompt is visible.
Done when: a real Gemini generation on the seeded prompt returns valid drafts that pass schema validation, and an invalid
tool name is rejected.
```

## 19. Build snapshots (agent versions)

```
Goal: know exactly which prompt and settings each run ran against.

Build (app/models/build_snapshot.py, services/builds.py):
1. A build = a version label with a snapshot {prompt, model, settings}; each run copies the snapshot it started with.
2. "Import from GAF": read the agent definition (prompt 4) and pin it as a NEW version label (for example
   gaf-2026-12-10), never overwriting a version older runs used. Store the content_hash and source.
3. A diff between two builds (prompt lines, model, settings) and a flag when GAF's live prompt differs from the pinned one.
Done when: tests prove import creates a new label, runs keep their copy, and the diff is correct.
```

## 20. Compare builds and the release gate

```
Goal: say whether build B is safe to ship compared with build A, over the same cases.

Build (services/build_comparison.py):
1. Per-case change between two builds (fixed, regressed, unchanged, unmatched), deltas of each metric, and pass@k change.
2. Refuse to compare runs judged by different rule versions unless explicitly overridden.
3. A release gate with explicit thresholds (no regression on smoke cases, pass^k not worse by more than X, no new forbidden
   tool calls), returning pass/fail and the reasons.
4. A human verdict can overrule the scorer's; show both.
Done when: tests cover each change type, the rule-version refusal and the gate's reasons.
```

---

# E. Trust and release

## 21. Judge validation (golden labels and calibration)

```
Goal: show whether the judge can be believed.

Build (services/judge_validation.py):
1. Golden labels: a person marks each rubric criterion Met / Not met on calls with a recording. No seeded labels.
2. A calibration re-judges the labelled calls N times and reports agreement, precision, recall, Cohen's kappa and stability
   (how often repeats agree), per criterion and overall, recording the rule version measured.
3. Block validation until enough labels exist (for example 50) and say how many are missing; never report a number on a
   handful of labels without a caveat.
Done when: tests use hand-computed confusion matrices to assert each statistic.
```

## 22. Human review

```
Goal: let a person overrule the machine on a simulated call, without erasing the machine's verdict.

Build (services/human_review.py): a decision {verdict pass|fail, reason, note, reviewed_at} stored apart from the eval
rows; the call detail shows both; comparison and the gate use the human verdict where present; reviewing an errored call
is refused.
Done when: tests prove the scorer's verdict is never changed.
```

## 23. Production versus simulation comparison

```
Goal: show the same metrics measured before deployment (simulated) and after (real calls) side by side.

Build: compare_runs(simulated_run, production_run) with metric means, delta and sample sizes; refuse a run of the wrong
source; mark metrics that exist on only one side. Use GAF-sourced real calls for the production side.
Done when: tests cover missing metrics on one side and the source check.
```

---

# F. Product surface

## 24. API layer

```
Goal: a small, stable HTTP API for everything the UI does.

Build (app/routers/): calls (list all GAF calls with status, one call, recording stream, promote), evals and runs,
rules, simulations (scenarios, drafts, runs, call detail, audio proxy), builds, compare, judge validation.
Rules: pydantic schemas with extra=forbid, pagination everywhere, per_page capped, no GAF secrets in any response, errors
are structured (code, message, hint), the audio route serves GAF's file in place with Range support.
Done when: an OpenAPI schema is generated and every route has an integration test.
```

## 25. Frontend

```
Goal: a UI a tester can use without reading docs.

Build (React 18, Vite, Tailwind 4):
1. Home: setup checklist (connect GAF, judge, run, label, validate) derived from real state.
2. Calls: a results page and a picker over ALL GAF calls with search, status filter, "select newest N", select, evaluate,
   cost estimate before running, progress banner, and a clear empty state that says whether GAF is not connected.
3. Call detail: transcript, audio with jump-to-turn, findings, criteria, metrics, tool calls with expected/forbidden marks.
4. Simulate: Cases (add from call history, generate from the agent prompt, write, edit conditions), Run (version, trials,
   cap, estimate), Review, Compare, Builds (import from GAF, diff).
5. Judge: rubric editor and validation.
Done when: the main flows are covered by browser tests against a seeded backend.
```

---

# G. Quality, safety and delivery

## 26. Test strategy

```
Goal: tests that fail for the right reasons and run fast.

Build: a second SQLite holding GAF's tables as the GAF test database, created from the same models, with GAF_ORG set to a
different number from voice-evals' own (so org mix-ups fail); a local WebSocket server that speaks GAF's protocol and
leaves database rows when the call ends; real-recording fixtures; pytest-xdist (-n 5); live tests guarded by RUN_LIVE=1
that use the real GAF and real keys.
Done when: the full suite runs in about 90 seconds in parallel and a deliberate org mix-up breaks a test.
```

## 27. Security and data protection

```
Goal: handle call audio and credentials responsibly.

Build: least-privilege credentials (prompts 3 and 5); redact tokens and passwords in logs and errors; mask phone numbers
in UI and exports; a retention rule for locally stored transcripts; confirm audio sent to Gemini or Deepgram is covered by
the organization's data policy; path-traversal protection on every file read; CORS limited to the UI origin.
Done when: a security checklist is documented and a test proves secrets never appear in an error body.
```

## 28. Cost, limits and observability

```
Goal: never be surprised by a bill or a stuck run.

Build: a cost estimate before every run (calls x judge cost, plus simulated call minutes), a hard spend cap and concurrency
cap per run, per-provider timeouts and retries, structured logs with run_id and call_id, a run timeline (queued, calling,
finalising, judging, scored) with durations, alerts for runs stuck longer than a limit, and counters for errored reasons.
Done when: a run over its cap stops cleanly and says so.
```

## 29. End-to-end acceptance

```
Goal: prove the two systems work together, from a clean checkout.

Scenario (automated where possible, manual where it spends money):
1. Start GAF (scripts/dev-up.sh) and voice-evals; configure the GAF settings; the health check is green.
2. List GAF calls; evaluate three real calls; each has a verdict, metrics and a playable recording.
3. Promote one unevaluated call; the case appears with its customer lines.
4. Generate drafts from the agent definition; approve two.
5. Run both cases against GAF as the simulator user; each shows a transcript, tool calls and audio read from GAF, and a
   verdict; voice-evals' database holds only ids, scores and measured times.
6. Compare this run with the previous build; the gate returns a decision with reasons.
7. Verify nothing was written to GAF except the simulated calls themselves (tagged simulator_).
Done when: every step passes and the checklist is recorded in the repo.
```
