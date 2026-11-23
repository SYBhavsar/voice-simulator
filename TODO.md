# To do

Live simulation of a real voice agent (`backend/app/simulation/live.py`). Newest state first.

## Open

- [ ] Keep an eye on `tests/test_line_conditions.py::test_a_live_call_down_a_bad_line...` (noise 2 + codec 3): it failed
      three of four runs before the agent's debug logging was turned off and passed in the first run after. One clean
      run is not proof; re-run it a few times.
- [ ] **`fast` / `slow` live tests** (`tests/test_caller_behaviors.py`): the words-per-second thresholds cannot prove the
      stretch against Gemini's own pace (baseline calls ran 2.6 to 3.5 w/s). Decide: replace with an exact check that
      stores `caller_speed_ratio` (audio length before and after the stretch) on the call detail, or loosen the
      thresholds.
- [ ] **Rotate the OpenAI API key** that the voice agent printed to its logs (`Authorization` header at DEBUG) before the
      fix below. Old log lines are in `/var/www/voice-calling-agent/logs/` and the dev server logs.
- [ ] Gemini sends occasionally stall for seconds (seen up to 24 s); this leaves all-zero holes in some recordings.
- [ ] `interrupts` was proven by one live call only; check how reliably Gemini reacts to the muted agent audio.

## Not built

- [ ] A recorded background-talk clip for `second_speaker` (it is two tones; ESC-50 has no speech).
- [ ] The real test-case generator (still `generator_provider = "mock"`; skipped on purpose).
- [ ] Recorded ambience beyond the five ESC-50 clips (engine, rain, vacuum cleaner, keyboard, washing machine).

## Still mock by default (`app/config.py`)

- [ ] `default_judge_provider = "mock"` (real Gemini and OpenAI judges exist)
- [ ] `asr_provider = "mock"` (real Deepgram client exists)
- [ ] `generator_provider = "mock"`
- [ ] `simulator_provider = "mock"` (`live` is the real one)

## Done

- [x] Live simulator: Gemini Live caller against the real agent over WebSocket
- [x] Line conditions on live audio: noise, second speaker, phone quality, dropped frames, latency, jitter
- [x] Caller behaviors: `interrupts`, `silence`, `fast`, `slow`, `changes`
- [x] Recorded ambient noise, `both_ways` bad line, caller accents
- [x] Voice agent: `websockets` logger set to WARNING (it logged every audio frame and the API key at DEBUG, which
      blocked its event loop and probably caused the 20 s stalls and the `1011 keepalive ping timeout` failures)
