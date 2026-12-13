# Merge the Call log into Review: todo list

Goal: one call screen (Review). Everything the Call log shows moves into Review, then the Call log is retired.
Frontend only: no backend or database changes unless an item says so.

Status key: `[ ]` not started, `[~]` implemented but not verified, `[x]` done. Tick `[x]` only when "Done when" holds,
checked in a browser or by build plus reasoning (say which).

Files: `frontend/src/Pages/Simulation/Review.jsx`, `CallLog.jsx`, `CallParts.jsx`, `TurnTimeline.jsx`, `Run.jsx`, `App.jsx`.

## Move into Review

- [~] 1. Event timeline
  - Today: Review has a simple timeline (turns, tool marks, findings). The Call log has a waveform with 4 lanes.
  - Fix: move `CallTimeline` and `eventsFor` out of `CallLog.jsx` into a shared file and use it in Review's centre panel.
  - Done when: Review shows the waveform and the turn-taking, tools, warnings and system lanes, and clicking seeks the audio.
  - Evidence: `CallTimeline`/`eventsFor` moved to `CallEvents.jsx`, rendered in Review's centre column. Build passes; seeking by click is unchanged code but not seen in a browser.
- [~] 2. Event filter pills
  - Today: only in the Call log.
  - Fix: add the "Show" pills and "Show every event type" under the timeline in Review.
  - Done when: toggling a pill hides or shows that lane's events.
  - Evidence: `CallEvents.jsx`: Show pills and 'Show every event type' filter `visible`, which feeds the timeline and list. Build only.
- [~] 3. Signal events list
  - Today: only in the Call log.
  - Fix: add the time-ordered list in Review, with click to jump the audio.
  - Done when: clicking an event moves playback to its time and selects it, and the current event is highlighted while playing.
  - Evidence: `CallEvents.jsx`: list click calls `playback.seek` and selects; `now` highlights the current event. Build only.
- [~] 4. Event detail panel
  - Today: tool arguments and response only appear in a hover tooltip in Review.
  - Fix: add the detail panel for the selected event (arguments, response, mocked or real, required or forbidden).
  - Done when: selecting a tool event shows its arguments, response and how it was answered.
  - Evidence: `CallEvents.jsx`: detail panel shows arguments, response, mocked or real, required or forbidden. Build only.
- [~] 5. Warnings from the call data
  - Today: Review shows only the judge's findings.
  - Fix: events for talked over, late to answer, forbidden tool called, condition missed its target and call errored come from the shared `eventsFor`.
  - Done when: a call with any of these shows the warning in the Warnings lane and list.
  - Evidence: `eventsFor` in `CallEvents.jsx` builds talk-over, late reply, forbidden tool, condition miss and errored warnings. Build only.
- [~] 6. Line conditions, measured
  - Today: one line of text in Review.
  - Fix: add the target-versus-measured table to Review's side panel.
  - Done when: the table shows for any call that has measured conditions.
  - Evidence: `ConditionsTable` in `CallParts.jsx`, shown in Review's side panel when `conditions_check` is non-empty. Build only.
- [~] 7. Metadata strip
  - Today: Review lacks duration, status and the human decision.
  - Fix: add a compact strip: case, customer, conditions, source, duration, status, human decision. Leave out the build label.
  - Done when: all fields show for a reviewed call, and "Not reviewed" shows otherwise.
  - Evidence: `CallMeta` in `CallParts.jsx`, shown in Review's centre column; no build label. Build only.

## Open any call

- [~] 8. Open calls that are not scored
  - Today: Review lists only scored and errored calls, so a running or queued call has nowhere to open.
  - Fix: when opened by call id, Review loads that call even if it is not in the queue. The decision panel is hidden until it is scored.
  - Done when: `/review?run=&call=` works for a queued, running, skipped and errored call.
  - Evidence: `Review.jsx`: callId starts from `?call=`, loads via `getCall` even outside the queue; the reset effect keeps non-scored calls; verdict and decision panels hidden until scored. Not opened in a browser. API gap: call detail `status` is 'running' when the call has no result row (queued/skipped), so Review reads the status from the run's call row instead.
- [~] 9. Run screen links
  - Today: "Call log" buttons on the Run screen link to the Call log route.
  - Fix: point them at Review with `?run=&call=`.
  - Done when: every "Call log" button opens that call in Review.
  - Evidence: `Run.jsx`: Call log links (including a new one on 'Not played' rows) go to `/admin/simulation/review?run=&call=`. Build only.
- [~] 10. Link back to the run
  - Today: the Call log links back to the run.
  - Fix: add a link to the run in Review's header.
  - Done when: the link goes to the run's Run screen.
  - Evidence: `Review.jsx` header: 'Back to run #N' link to `/admin/simulation/run` (the Run screen follows the shared run id). Build only.

## Retire the Call log

- [~] 11. Keep old URLs working
  - Fix: make `/admin/simulation/calls/:callId` redirect to Review with the call id and its run.
  - Done when: an old Call log link opens the right call in Review.
  - Evidence: `App.jsx`: `CallRedirect` fetches the call, then `<Navigate replace>` to Review with run and call. Build only.
- [x] 12. Remove dead code
  - Fix: delete `CallLog.jsx` and its route once nothing imports it.
  - Done when: `npx vite build` passes and a search finds no reference to it.
  - Evidence: `CallLog.jsx` deleted, route now uses `CallRedirect`; grep finds no `CallLog` reference in `frontend/src`; `npx vite build` passes.
- [x] 13. Remove the self-link
  - Today: Review has a "Call log" button that links to the page being removed.
  - Done when: the button is gone.
  - Evidence: `Review.jsx`: the 'Call log' button is removed; grep finds no link to the calls route left in Review.

## Order

1. Items 1, 5 (shared timeline and events), then 2, 3, 4.
2. Items 6, 7.
3. Items 8, 9, 10.
4. Items 11, 12, 13 last, after everything above is checked.

## Open decisions

- Item 7: leave out the build label (agent versions are deferred)? Assumed yes.
- Item 8: should a running call update live in Review, or only show what is stored when opened? Assumed only what is stored.
