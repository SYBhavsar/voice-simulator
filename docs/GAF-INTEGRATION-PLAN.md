# Plan: connect voice-evals to GAF (graas-agent-foundry)

Branch: `gaf-integration`. Status: implemented (commits 1 to 6); the real end-to-end check against a live GAF is pending a `GAF_TOKEN`.

Deviations from this plan: calls from the mock simulator and the recorded-case input keep their stored conversation and
local audio (they have no GAF call), so `scenario_recordings` and the mock simulator stay; a simulated call placed
through GAF keeps GAF's call id plus the turn times this side measured (`conversation.turn_times`); production calls'
tool metrics are unchanged, because those metrics need an expected outcome that only simulated cases have.

## Goal

voice-evals becomes a thin tool on top of GAF. **GAF owns everything about a call.** voice-evals only
**simulates** and **evaluates existing calls**.

## Principles

1. **Simulator acts only as a user.** It places a call to GAF's agent exactly as a user would, and nothing more.
2. **GAF is the system of record.** The call, its transcript, its events and its recording are created and stored
   by GAF. voice-evals never writes to any GAF table and keeps no copy of a call.
3. **voice-evals stores only eval output**: scores, errors, runs, rubrics/rules and golden labels, in its own
   database, each tied to a GAF `call_id`.
4. **Evaluate existing calls.** Any call GAF already holds (real or simulated) can be judged by `call_id`.

## Current state (what changes)

| Area | Today | Target |
|---|---|---|
| Agent under test | Separate VoiceCallingAgent at `AGENT_WS_URL=ws://localhost:8001/call/ws` | GAF playground voice WebSocket |
| Calls | Stored in voice-evals' own SQLite (calls, transcripts, recordings, imports from `cartlyst2`) | Read from GAF by `call_id`; only a thin reference kept |
| Tool calls / latency | Inferred or taken from the agent socket events | Read from GAF's `voice_call_logs` |
| Recording | Written by the simulator (stereo WAV) and stored locally | GAF's own recording, fetched via its recording path |

## GAF surfaces used

- **Simulate:** `WS /api/v1/chat-playground/voice/ws?token=<user PAT>&channel_id=<agent>`.
  Binary frames are PCM audio both ways. The client sends JSON `{"type":"end_call"}` to hang up. GAF replies with
  `{"type":"connected","call_id":...}`. Calls are authenticated as the token's user and organisation.
  `channel_id` is not a foreign key: it is a free-form conversation key (`chat_sessions.recipient_id`, scoped by
  user and organisation). GAF creates the chat session if the key is new. The agent comes from the pick stored on
  that chat, or the organisation's default voice agent when there is none.
- **Evaluate:** read-only access to GAF's MySQL (`cartlyst2`):
  - `voice_chats` (`call_id`, `role`, `message`, `type`, `created_at`): the transcript.
  - `voice_call_logs` (`call_id`, `event_type`, `data` JSON, `occurred_at`): events. Useful types: `tool_call`,
    `tool_result`, `ttfa_latency`, `interrupt`, `dead_air`, `call_summary`, `session_started`,
    `recording_started`, `voice_error`. Ignore the high-volume noise (`provider_event_*`, `audio_chunk_*`,
    `vad_signal`, `loop_lag`).
  - `playground_voice_calls`, `plivo_voice_calls`, `whatsapp_voice_calls`, `chat_sdk_voice_calls`: call rows
    and recording paths.

## Work items

1. **Config.** Remove `AGENT_WS_URL`. Add to `backend/.env` and `.env.example`: `GAF_WS_URL`, `GAF_TOKEN`,
   `GAF_DB_URL` (read-only). No secrets committed. The token is the user's login token, supplied by the user in
   `backend/.env`; it must be accepted by GAF's WebSocket auth (a personal access token looked up by its SHA-256
   hash), to be verified on first connect.
   **Channel id naming:** the simulator builds `channel_id` itself, prefixed so simulated chats are easy to spot in
   GAF: `simulator_<call_id>` for a normal run (a fresh chat each time), and `simulator_<persona_id>` for a repeat
   run of the same persona. A reused key continues the same GAF chat (history and fixed agent pick), so repeats
   are opt-in.
2. **GAF reader** (`app/gaf/`): read-only SQLAlchemy engine; functions to list calls, and to load a call's
   transcript, events and recording by `call_id`; map into the existing `Conversation`/`Turn`/`ToolCall` model.
3. **Simulator client.** Replace the VoiceCallingAgent connection in `app/simulation/live.py` with a GAF WebSocket
   client. Keep the Gemini Live caller, pacing and end conditions (`hang_up`, max length, stuck). After the call,
   record only the returned `call_id`.
4. **Evaluate from GAF.** The judge and metrics take their input from the GAF reader. Metrics for tool calls,
   response gap, interruptions and dead air come from `voice_call_logs` events.
5. **Schema.** Replace stored call/transcript/recording tables with a thin call reference (GAF `call_id`, source,
   org). Keep eval results, runs, rubrics and golden labels. Alembic migration; existing eval results are kept,
   stored call copies are dropped once the import is replaced.
6. **Remove dead paths.** The VoiceCallingAgent path, the `cartlyst2` to SQLite import and stored-recording
   code, the demo-call seeding, and the frontend that depended on them.
7. **Frontend.** Calls page lists GAF calls by `call_id`; Simulate shows the GAF `call_id` of each simulated call.
8. **Tests.** Reader tests against a small fixture MySQL or recorded rows; simulator client tested against a
   local fake of GAF's WebSocket (test double only, per the project's no-fakes-in-product rule); keep existing
   judge and metric tests green. `ruff` and `mypy` clean.
9. **Docs.** Update README, USAGE and `.env.example`.

## Open questions

- Whether GAF has `playground_pick_required` on. If it does, a fresh `simulator_...` key is rejected (close code
  4003) until that chat has a voice agent picked.
- Whether the login token is accepted by the voice WebSocket (to be checked with one test connection).
- Reader database: main `cartlyst2` (read-only user, simulated calls visible at once) versus the `cartlyst2_cp`
  copy (stale, no writes possible). Recommendation: main `cartlyst2`, read-only.
- Audio format and the JSON events GAF's playground socket sends (sample rate, transcript and tool-call events).
  To be confirmed from GAF's transport code before the simulator client is written.
- Tagging: the `simulator_` prefix on `channel_id` (`chat_sessions.recipient_id`) is the convention that tells
  simulated calls apart from real ones, with no GAF-side change.

## Out of scope

- Any change to GAF itself.
- Writing to GAF's database from voice-evals.
- Changing the cloned `cartlyst2_cp` database (kept only as a stale copy for experiments).

## Order of work

1 config, 2 GAF reader, 4 evaluate from GAF, 5 schema, 3 simulator client, 7 frontend, 6 remove dead paths,
8 tests, 9 docs. Each step lands as its own commit on `gaf-integration`.
