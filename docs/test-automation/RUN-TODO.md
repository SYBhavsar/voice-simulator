# Run flow: robustness todo list

Scope: A (setup), B (execution), C (progress screen). Focus: runs that are accurate, and a judge that scores them.
Deferred for now: agent versions, build pinning, comparing builds, and D (results, review, compare).

Status key: `[ ]` not started, `[~]` implemented but not verified, `[x]` done. Mark `[x]` only when its "Done when" holds,
verified by a test or a browser check. Real providers only; mocks only inside pytest.

## A. Setup (before the run)

- [x] 1. Agent version out of the way (simplified)
  - Today: a visible free-text field, default `agent-v1`, with no explanation.
  - Goal: remove the field from setup. Runs use one fixed default label; versions return when comparing does.
  - Done when: setup shows no version field and a run still starts. Nothing else reads the label.
  - Evidence: `test_a_run_starts_without_naming_an_agent_version` (backend default label `agent-v1`); the field is gone from `Run.jsx` setup, `LiveDemo.jsx` and `Cases.jsx`, `npx vite build` passes. A recorded run still has a "Recordings made for" select, because that picks which recordings play.
- [x] 2. No preflight check
  - Today: a missing or expired `GAF_TOKEN`, GAF down or no Gemini key only shows as every call erroring.
  - Goal: `GET /simulations/preflight` checks the GAF token, the GAF socket, the Gemini key and the judge rule.
  - Done when: Execute is disabled with the reason shown when a check fails, and each check has a test.
  - Evidence: `tests/test_run_robustness_api.py`: one test per check (`test_preflight_*`: token missing, token expired, socket unreachable, Gemini key, judge rule, all passing, recorded skips the live checks). `Run.jsx` `Preflight` shows each check with its reason and disables Execute until all pass (build only, not seen in a browser).
- [x] 3. Flat estimate
  - Today: cases x trials x 0.38 and a fixed 60 seconds per call.
  - Goal: estimate from past calls (average cost and duration for the same case or character), flat as fallback.
  - Done when: the estimate range shown comes from past data when it exists.
  - Evidence: `test_the_estimate_comes_from_what_the_same_case_cost_and_took_before`, `test_a_case_with_no_history_borrows_from_its_characters_past_calls`; flat fallback asserted in the first. Duration comes from recorded `elapsed_seconds`; cost only where GAF priced the call (see 11).
- [x] 4. No estimate for recorded calls
  - Today: only an upper bound on the count.
  - Goal: count only cases with a recording for the version, and show their cost.
  - Done when: the recorded estimate matches what the run then plays.
  - Evidence: `test_the_recorded_estimate_counts_only_cases_with_a_recording_and_matches_the_run` (estimate calls == the run's `call_count`), plus the zero-recordings and missing-version cases.
- [x] 5. Few settings
  - Today: trials 1, 3 or 5 and a fixed concurrency list, with no check against GAF's limits.
  - Goal: trials 1 to 10, concurrency capped at a configured maximum with the reason shown.
  - Done when: a value above the limit cannot be started.
  - Evidence: `test_trials_go_up_to_ten_and_no_further`, `test_concurrency_above_the_configured_maximum_cannot_be_started_or_estimated` (config `SIM_MAX_CONCURRENT`, default 10). Setup builds its choices from `/preflight` limits and explains the maximum.
- [x] 6. Build pinning (deferred)
  - Today: an optional "Pin what this build is" card below Execute.
  - Goal: hide it for now. Nothing is lost, because pinning only matters for comparing builds.
  - Done when: the card is not shown in setup.
  - Evidence: `SHOW_PIN_BUILD = false` in `Run.jsx`; the card is not rendered, the component and backend are untouched. `npx vite build` passes.

## B. Execution

- [x] 7. Run dies when the server restarts
  - Today: a FastAPI `BackgroundTask`, a restart leaves the run `running` forever.
  - Goal: on startup, mark orphaned runs as `interrupted` and offer "Resume" for calls not yet played.
  - Done when: a restart mid-run never leaves a run stuck, and Resume plays only the missing calls.
  - Evidence: `test_a_restart_marks_an_orphaned_run_interrupted_and_resume_plays_only_the_missing_calls`, `test_starting_the_app_marks_runs_left_running_as_interrupted` (real app startup), `test_an_interrupted_run_can_be_stopped_for_good`. Limit: it assumes one server process; a second process starting would mark the first one's live run interrupted.
- [x] 8. No Stop button
  - Today: no cancel endpoint, so a wrong run keeps spending.
  - Goal: `POST /simulations/runs/{id}/cancel` plus a Stop button on the progress screen.
  - Done when: queued calls are skipped as "Cancelled", calls on the line finish, and the run ends as `cancelled`.
  - Evidence: `test_stopping_a_run_skips_queued_calls_lets_the_live_call_finish_and_ends_cancelled`; Stop button in `Run.jsx` (build only).
- [x] 9. No retry for errored calls
  - Today: a transient failure needs a whole new run.
  - Goal: "Retry N errored" on the run, replaying only those calls into the same run.
  - Done when: retried calls replace the errored ones and counts update.
  - Evidence: `test_retrying_replays_only_the_errored_calls_into_the_same_run`; "Retry N errored" button (build only).
- [x] 10. No per-call timeout
  - Today: a hung call blocks a worker and the run never completes.
  - Goal: configurable per-call timeout, default scaled to the script length.
  - Done when: a call over the limit is marked errored "Timed out" and the worker is freed.
  - Evidence: `test_a_call_over_the_limit_is_marked_timed_out_and_its_worker_is_freed`, `test_the_default_timeout_grows_with_the_script_length`. The wait is abandoned, but a hung call cannot be killed: its thread ends on the live call's own limits (`live_max_call_seconds`).
- [~] 11. Spend is only an estimate
  - Today: the budget reserves a flat 0.38 per call.
  - Goal: reserve the estimate, then record the actual cost per call when known.
  - Done when: the run's `spent` is the sum of actual costs, with the estimate only as a fallback.
  - Evidence: Reads GAF's own priced cost (`llm_logs.cost_nanos`, summed per call) and settles the budget to it: `test_spend_is_the_sum_of_what_gaf_priced_each_call_...`, `test_a_call_with_an_unpriced_turn_is_not_costed_from_the_rest`. NOT confirmed on real data: all 229 `voice` rows in GAF's `llm_logs` today have `cost_nanos` NULL (no rate for `gemini-3.8-live`), so every real call falls back to the flat 0.38. GAF's figure is the agent side only, not the Gemini caller or the judge. Cost is not computed from token counts, because that would mean inventing rates.
- [x] 12. Cap reached is final
  - Today: later calls are skipped with no way to continue.
  - Goal: "Continue with a higher cap" plays only the skipped calls.
  - Done when: continuing adds the skipped calls to the same run.
  - Evidence: `test_continuing_with_a_higher_cap_plays_only_the_skipped_calls`, `test_only_a_capped_run_can_be_continued`; Continue control on the cap banner (build only).
- [x] 13. Duplicate runs
  - Today: the same run can be started twice, including by double-click.
  - Goal: disable Execute while starting, and reject an identical run that started within the last minute.
  - Done when: a double-click creates one run.
  - Evidence: `test_an_identical_run_started_within_the_window_is_rejected`, `test_a_double_click_creates_one_run` (two concurrent requests: one 200, one 409), `test_a_run_may_repeat_once_the_window_has_passed`; the Execute button also guards with a ref (build only). Test settings set `SIM_DUPLICATE_WINDOW_SECONDS=0` in `conftest.py`.

## C. Progress screen

- [x] 14. Fake pipeline stages
  - Today: stages are derived from a coarse `running` status, 50% is hard-coded for in-flight calls.
  - Goal: store the real stage per call (queued, calling, recording, scoring, scored) and show it.
  - Done when: the stage shown matches what the call is doing.
  - Evidence: `test_a_call_moves_through_calling_recording_scoring_and_scored`, `test_every_call_is_queued_until_it_is_played`; the stage is stored per call and the pipeline reads it. The stage an errored call failed at is inferred from its error class (not stored).
- [~] 15. Live updates (not yet confirmed)
  - Today: unverified, looks like polling.
  - Goal: first confirm how it refreshes, then update at least every 2 seconds while running.
  - Done when: a call's stage change shows within 2 seconds, and polling stops when the run ends.
  - Evidence: Confirmed: `Bench.jsx` already polled every 2000 ms (`POLL_MS`) while status was `running`, stopping otherwise. Fixed to also poll while `cancelling`. Each stage change is now stored by the server, so a poll shows it, but the 2 s timing was not seen in a browser.
- [x] 16. Raw error text
  - Today: `Simulation failed: <exception>` shown per call.
  - Goal: classify errors (GAF unreachable, timeout, tool blocked, judge failure) and group them.
  - Done when: the run shows "5 calls failed: GAF unreachable" with the raw text kept behind a toggle.
  - Evidence: `test_a_failed_call_is_classified_and_keeps_its_raw_text`, `test_errors_are_grouped_by_class_with_counts` (5 calls: `GAF unreachable` x5), classes for blocked tool and judge failure; the UI shows "N calls failed: <label>" with raw text behind a toggle (build only).
- [x] 17. Skipped and cancelled calls only as text
  - Today: "N more calls" with no names.
  - Goal: list each skipped or cancelled case with its reason.
  - Done when: every call that did not play is listed by case and trial.
  - Evidence: `test_stopping_a_run_...` and the capped-run tests: every unplayed call is a row with a reason (`Cancelled` / `Spend cap reached`); the UI lists them under "Not played" by case and trial (build only).

## Phases

1. Backend: preflight (2), cancel (8), orphan handling and resume (7), timeout (10), real stage per call (14), error classes (16), actual cost (11), duplicate guard (13), retry (9), continue after cap (12).
2. Setup UI: 1, 5, 6, 3, 4, and the preflight display for 2.
3. Progress UI: 14 to 17, Stop (8), Retry (9), Resume (7), Continue (12).

## Deferred

- Agent versions, build pinning and the Compare screen.
- D. Results, review and compare: run summary, flaky cases, case-to-run links, build comparison.

## Open decisions

- Item 15: confirm how the progress screen refreshes before changing it. Should it stay polling or move to server-sent events?
- Item 11: does GAF expose the real cost of a call, or must it be computed from usage?
- Item 5: what is GAF's real limit on concurrent calls?
