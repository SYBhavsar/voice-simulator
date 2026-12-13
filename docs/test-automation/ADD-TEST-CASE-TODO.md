# Add test case: robustness todo list

Goal: "Add cases" becomes one modal with two paths, **Generate** (from a call or pasted text) and **Write manually**.
Every path ends in the same editable preview and saves only on **Save**.

Status key: `[ ]` not started, `[~]` in progress, `[x]` done. Mark an item done only when its "Done when" holds.

## A. Structure and UI

- [~] 1. Modal with 2 paths
  - Today: inline panel with 5 tabs.
  - Goal: one modal, Generate and Write manually.
  - Done when: Esc or backdrop asks before discarding edits.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). frontend/src/Pages/Simulation/AddCasesModal.jsx (`requestClose` confirms on Esc, backdrop, Close).
- [~] 2. One result for every path
  - Today: calls save at once, text makes drafts, manual saves at once.
  - Goal: editable preview, saved only on Save.
  - Done when: nothing is created before Save on any path.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Preview/Save in AddCasesModal.jsx; backend reads are `preview-batch` and `generate-preview` (tests: test_a_preview_says_what_each_call_would_become_and_creates_nothing, test_generate_preview_returns_unsaved_drafts_with_an_honest_count).
- [~] 3. Preview before saving a call
  - Today: promoted on click.
  - Goal: show script and replay mode first.
  - Done when: calls with no customer turns are flagged before any save.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Calls without customer turns come back `failed` from preview-batch and are listed before Save (test_a_preview_says_what_each_call_would_become_and_creates_nothing).

## B. From a call

- [~] 4. Batch promote with per-call status
  - Today: sequential loop, one error, partial results.
  - Goal: `POST /calls/promote-batch` returns created, existing or failed with a reason.
  - Done when: modal lists each status and Retry works on failures.
  - Evidence: Implemented; test_a_batch_reports_created_existing_and_failed_per_call_and_keeps_the_good_ones, test_a_failed_call_can_be_retried_once_it_can_be_promoted. Modal lists each status with a Retry button (AddCasesModal.jsx), not exercised in a browser. Not run by me.
- [~] 5. Useful title and goal
  - Today: "Replay of call X", goal is the first line.
  - Goal: generated, editable title and goal.
  - Done when: preview shows a meaningful title, call id stays as a chip.
  - Evidence: Implemented; test_a_call_preview_has_a_meaningful_title_a_goal_the_script_and_the_replay_mode. Title/goal come from Gemini when GENERATOR_PROVIDER=gemini, otherwise from the findings or first customer line (`describe_call`); call id is a chip. Not run by me.
- [~] 6. Expected outcome visible
  - Today: no expected or forbidden tools, no warning.
  - Goal: tool fields in the preview.
  - Done when: empty state reads "Scored by rubric judge only".
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Empty state reads "No tool expectations: scored by the rubric judge only." (CaseEditor.jsx).
- [~] 7. Replay quality visible
  - Today: `replay_note` never shown.
  - Goal: replay mode and note shown, strict/script toggle.
  - Done when: toggle is disabled with a reason when strict is unavailable.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Toggle disabled with `replay_note` as the reason (CaseEditor.jsx); backend: test_a_call_preview_has_a_meaningful_title_a_goal_the_script_and_the_replay_mode.
- [~] 8. Already-promoted calls shown
  - Today: hidden from the list.
  - Goal: greyed "Already a case" with a link.
  - Done when: the link opens that case.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). CallPicker greys the row, shows "Already a case: open it", which closes the modal and opens that case (AddCasesModal.jsx, Cases.jsx `onOpenCase`).
- [~] 9. Failed call becomes a regression test
  - Today: not possible.
  - Goal: judge findings pre-filled, new "Expected behaviour" field.
  - Done when: the judge reads the field as extra criteria.
  - Evidence: Implemented; test_a_failed_call_is_previewed_with_its_findings_as_expected_behaviour, test_expected_behaviour_is_scored_by_the_rubric_judge_as_an_extra_criterion (migration 0021, `with_expected_behaviour` in services/rules.py). Not run by me.

## C. From a prompt

- [~] 10. Clear single Generate input
  - Today: vague wording, 3 tabs.
  - Goal: one input with a kind selector and help line.
  - Done when: help says each rule or fact becomes one case.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Kind selector + one textarea; help says each rule or fact becomes one case.
- [~] 11. Drafts carry tools and mocks
  - Today: empty tool expectations and mocks.
  - Goal: agent tool list passed to the generator.
  - Done when: drafts propose expected and forbidden tools and mocks.
  - Evidence: Partly: generator takes the tool list and returns tools, mocks and expected behaviour (`gemini_generator`, test_generated_cases_only_name_tools_the_agent_has_and_carry_mocks, live test_live_gemini_proposes_tools_and_mocks_for_a_prompt behind RUN_LIVE=1). The offline mock generator proposes none. Not run by me, live path never run.
- [~] 12. Honest count, progress, no silent truncation
  - Today: "up to N", no progress, 8000-char cut.
  - Goal: "Generated N of M", spinner with Cancel, chunking.
  - Done when: long text is chunked, and a shortfall shows its reason.
  - Evidence: Implemented; test_a_shortfall_says_why, test_long_text_is_chunked_so_the_end_is_not_cut_off; UI shows "Generated N of M", reason, spinner and Cancel (AbortController), not exercised in a browser. Not run by me.
- [~] 13. Duplicate detection
  - Today: duplicates are created.
  - Goal: compare with existing cases.
  - Done when: duplicates flagged "Looks like X" and unchecked by default.
  - Evidence: Implemented; test_a_draft_that_looks_like_an_existing_case_is_flagged_with_which_one. Flagged cases are unchecked by default (`fromGenerated`). Not run by me.

## D. Manual

- [~] 14. Tool rule stated up front
  - Today: error after clicking Add.
  - Goal: rule at the top, Save disabled until met.
  - Done when: inline message by the field.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Rule shown above the pickers; error and disabled Save while unmet (CaseEditor.jsx, caseForm.js `problems`).
- [~] 15. Tool picker
  - Today: free-text, comma separated.
  - Goal: multi-select plus validated "other".
  - Done when: a typo cannot be saved.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). ToolPicker: multi-select, other name validated by pattern, a name not seen in the logs needs "Add anyway". Backend also rejects invalid forbidden tool names (test_an_invalid_edit_fails_that_call_only).
- [~] 16. Better form
  - Today: persona defaults to "A caller.", textarea script, `{}` arguments.
  - Goal: per-turn script rows, optional JSON arguments.
  - Done when: turns can be added, removed and reordered, and arguments validate on blur.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Per-turn rows with add, remove, up, down; arguments optional, validated on blur; persona no longer defaults to "A caller.".
- [~] 17. Partial work and field-level errors
  - Today: nothing kept, raw 422.
  - Goal: state kept across close, live collision check.
  - Done when: reopening keeps the form, and title/key collisions show before Save.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Form kept in localStorage across close/reopen (Cases.jsx); live check via GET /scenarios/check (test_the_check_reports_a_taken_key_and_a_taken_title_before_saving).

## E. Cross-cutting

- [~] 18. Settings before Save
  - Today: conditions, voice, mocks, tags only after creation.
  - Goal: collapsible sections in the preview.
  - Done when: all can be set before Save.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). Collapsible Line conditions, Voice, Mocked tools, Tags in CaseEditor.jsx.
- [~] 19. One error helper
  - Today: 3 parsing shapes.
  - Goal: `apiError()`.
  - Done when: used everywhere in this flow.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). frontend/src/Utils/apiError.js (`apiError`, `fieldErrors`) used in the modal and Cases.jsx.
- [~] 20. One post-save handler
  - Today: select, focus and close differ per path.
  - Goal: `onSaved(ids)`.
  - Done when: same result and toast on every path.
  - Evidence: Implemented; `vite build` passes. Not exercised in a browser or by a frontend test (no frontend test runner in the repo). `onSaved(ids)` in Cases.jsx; one toast, closes the modal.

## Phases

1. Backend: `promote-batch`, tools endpoint, duplicate detection, `expected_behaviour`. Goal: integration tests pass.
2. Modal shell: 1, 2, 3, 18, 19, 20. Goal: shared preview works with a stub path.
3. Manual path: 14-17. Goal: a valid case can be written and saved.
4. Call path: 4-9. Goal: a batch of calls can be previewed and saved.
5. Prompt path: 10-13. Goal: pasted text yields reviewable, deduplicated drafts.

## Decisions

- Tool list (11, 15): the tools used in that call, from the voice call logs (`GET /simulations/tools?call_id=`); without a call, every tool seen in the voice call logs. A validated "other" name is allowed.
- Item 9: `expected_behaviour` field added; the rubric judge reads it as one more criterion.

Items stay `[~]` (not `[x]`) until the tests are run and the UI is checked in a browser.
