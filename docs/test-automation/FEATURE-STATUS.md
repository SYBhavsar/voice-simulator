# Voice Evals: feature status

As of 9 Nov 2026. Every feature of the system, what it should do, what it does now, what has to change, and
whether more work is needed.

**Verdict.** For the prototype scope in `TODO.md` the build is complete. For real use, more work is needed, and
nearly all of it is data and keys, not code: the judge, the speech-to-text, the customer and the audio are still
mocks, so every number on screen is scripted. Section 5 lists what you need to decide or supply.

**Status words.** *Done*: built and covered by tests. *Partly*: works, with a stated limit. *Not built*: absent.
*Skipped*: left out on purpose in `TODO.md`.

**What "tested" means here.** The backend has integration tests that pass (`pytest`, `ruff` and `mypy` clean).
The UI has no automated tests by your decision. An agent clicked through the screens once in a throwaway copy, and
every screen loads without script errors, but no person has used them yet.

## 1. Evaluation system (existed before the test bench)

| Feature | Expected | Now | Change needed | More work? |
|---|---|---|---|---|
| Call list and evaluation (Calls) | List real calls, run the judge, show pass or fail with findings | Done. Works on the mock judge | Real judge key (Gemini or OpenAI) to get real verdicts | Keys only |
| Rubric judge and rubric editor (Judge) | Define what a good call is; the judge scores against it | Done | None | No |
| Rule versioning | Edits create versions; runs pin the version they started with | Done | None | No |
| Metric registry | Timing, accuracy and tool metrics scored on every call, skipped when a call cannot support them | Done (`app/metrics`) | More metrics are added there, not here | No |
| Eval logs (Past runs) | History of evaluation runs and their results | Done | None | No |
| Judge validation | Compare the judge with human golden labels, keep calibrations | Done | 50 or more real human labels, or the agreement figure means little | Data |
| Speech-to-text | Turn a recording into timed turns with speakers | Mock works. Deepgram provider written | Deepgram has never run against the live API; first real recording is the test. Real recordings are mono, so speakers come from diarization, and whoever speaks first is assumed to be the agent | Yes, a short check |
| Recording formats | Judges, speech-to-text and the browser can read real call dumps | Done. Real dumps are Matroska (.mkv) holding mono 24 kHz FLAC; they are unwrapped to a cached FLAC (a WAV for OpenAI). All 78 in the imported sample convert | Cache has no cleanup; the 25 MB limit is checked on the FLAC, so a very long call as OpenAI's WAV could exceed it | Optional |
| Home checklist | Guide first-time setup | Done (your uncommitted work) | Commit it | No |

## 2. Test bench: what it does

| Feature | Expected | Now | Change needed | More work? |
|---|---|---|---|---|
| Test runs and call tagging | A run plays chosen cases on a build; each call carries run, case, build and repeat | Done | None | No |
| Run comparison and release gate | Baseline against candidate: per-case pass rate, regressions, improvements, unmatched cases, metric deltas, judge-rule check, pass or blocked verdict | Done | Human decisions can feed it (see below) | No |
| Flaky-case quarantine | A flaky case still runs but is left out of the verdict | Done | None | No |
| Tool mocking | Agents get canned tool answers; no test creates real orders | Done. Unmocked tools are blocked and the call errors | `TODO.md` says unmocked tools should run live instead. Decide (section 5) | Decision |
| Concurrency, trials, spend cap | Several calls at once, repeats, a cap that is never exceeded, an estimate | Done (1 to 10 at once, cap enforced) | Cost is one configured figure (`SIM_COST_PER_CALL`) until there are real prices | Later |
| Production failure to test case | Promote a failed real call; keep a link to it | Done. Works on real stored transcripts | None | No |
| Conditions per case | Noise, second speaker, audio quality, latency, jitter and four caller behaviours, each measured on the call | Done on generated tone audio | Effect on a real agent is untested | Yes, with a real agent |
| Voice characters | A library of customer voices, one per case | Partly. Six fixed characters change the mock caller's pauses and pace | Real voices need a text-to-speech engine and a persona model | Yes, large |
| Strict replay | Replay the original caller and flag where the agent diverges | Partly. Replays the caller's timing, flags talk-overs and late replies | The recording is one mixed track, so the caller's own audio is not replayed. Needs recordings with a separate caller channel | Yes, needs recordings |
| Suites and tags | Tag cases; run a whole suite | Done (smoke, regression, adversarial, promoted, plus your own tags) | None | No |
| Human review | Agree with or overrule a verdict; comparison can use it | Done, behind a toggle that defaults to on | None | No |
| Generated draft cases | Generate cases from the prompt or knowledge base; you approve them first | Partly. Works, but the generator is a deterministic template, not an LLM | Plug in a real LLM generator (registry exists) | Yes, with a key |
| Pinned build snapshots | Pin a build's prompt, model and settings; show what changed between builds | Done | None | No |
| Pre-recorded calls as input | Use recorded calls instead of the simulator | Done. Sidecar JSON describes each | Real recordings, not tones | Data |
| Live demo player | Play a call in the browser | Done | None | No |

## 3. Test bench: screens

| Screen | Expected | Now | Change needed | More work? |
|---|---|---|---|---|
| Cases | List, filter by suite, edit in a drawer, add from history, a scenario, a prompt or a knowledge text | Done. Matches the artifact | None | No |
| Run | Set up (source, build, trials, concurrency, cap, estimate), then live progress and call rows | Done. Live progress is approximate because the API only says "running" | Per-stage progress would need the backend to report stages | Optional |
| Review | Queue, timeline, transcript, verdict and your decision | Done | Review queue wraps to three filter rows, the artifact has two | Cosmetic |
| Call log | Meta, lane timeline, events, transcript, verdict | Done | "Started at" is missing (no data) | Optional |
| Compare | Gate, KPI cards, metrics, case tabs, side-by-side cases, what changed | Done | Gate reason wording comes from the backend | Cosmetic |
| Look and feel | Match the design artifact exactly | Matches closely in light, dark and narrow. Remaining differences are data | See section 4 | No |

## 4. Known gaps and small issues

| Item | Detail | Needs |
|---|---|---|
| Features with no backend, left out | Execution targets (WebSocket, WebRTC, phone), pause and retry, the raw event log, the waveform preview in the case editor, per-case repeats, the pass-rate-flag control, a "Calls live" card | Only if you want them: each needs backend work first |
| Condition wording | The app says "Phone quality, 3% drops", the artifact says "Phone quality + drops" (`conditions.js`) | A one-line change if wanted |
| Run screen console message | A 404 appears in the browser console when a build has no pinned snapshot. It is the lookup for the pin, and expected | Optional tidy |
| UI behaviour not seen by a person | Live runs at narrow widths, dark mode on Compare and Run, capped and errored call visuals | A manual pass |
| README is behind | Section 10 does not list suites, human review, drafts, snapshots | Refresh |

## 4b. Tried on real call data (9 Nov)

A read-only sample of 120 real calls (40 each from Plivo, WhatsApp and playground) and their recordings was copied
from the local MySQL (`cartlyst2`) into a separate SQLite file, with the organisation remapped and phone numbers
masked. The app runs on it (ports 8020 and 5195); `demo.db` and the real database are untouched.

| Result | Detail |
|---|---|
| Table layout | Matches ours; the calls load unchanged |
| Pipeline | All 120 calls evaluated; promoting a real call and replaying it works |
| Recording format | Real dumps are `.mkv`: fixed (see section 1) |
| What it proves | Plumbing only. The mock judge ignores the audio, so all 120 calls got the same scripted transcript. Real quality needs a judge key and a Deepgram key |
| Real tool calls | The log table holds 150 real tool calls across 102 calls. They are not used yet and could feed the tool metrics |

## 5. What you need to do or decide

1. **Keys.** A Gemini or OpenAI key (judge) and a Deepgram key (speech-to-text). Until then all scores are scripted.
2. **Real recordings and labels.** Real call recordings, ideally with the caller on a separate channel, and 50 or more human labels for judge validation.
3. **Decide the unmocked-tool rule.** Blocking (current) or running live. Blocking is safer: a live tool in a test could create a real order.
4. **Decide the customer simulator.** Voices and persona behaviour need a text-to-speech engine and a model. This is the biggest piece of work left, and the only one that changes what the product can prove.
5. **Commit your own work.** All the test bench work is committed. Your own `App.jsx`, `Shell.jsx`, `index.css`, `Hooks/`, `Home/` and `docs/` are not.
6. **Tidy.** Seven database backups in `backend/` (`demo.db.bak-before-00NN`) can be deleted once you are happy. `backend/real.db` and `backend/real_storage/` (about 280 MB of real recordings and converted copies) must not be committed; consider adding them to `.gitignore`.
7. **Try it by hand.** One pass through Cases, Run, Review and Compare as a user, since only an agent has clicked them.

## 6. Skipped on purpose (no work needed unless you change your mind)

Triggers (CI, nightly, canary), coverage map, auto-improve, customer stop rules, execution target choice, a per-call
seed and a condition matrix. See `TODO.md`. The release gate already exists, so a CI job can use it later.

## 7. Bottom line

- **Prototype scope:** complete. Nothing in `TODO.md` that has a backend is missing.
- **Before real use:** more work needed, mainly keys, real recordings and labels, the real customer simulator and a
  first run of the Deepgram path.
- **Code changes you must make:** none. Two optional decisions (unmocked tools, wording) and the commit.
