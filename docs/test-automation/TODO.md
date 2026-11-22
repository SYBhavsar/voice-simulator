# Test automation: artifact todo list

Items still missing from `README.md`, built into the prototype one at a time. Mark an item done only
when it is in the published artifact.

Artifact: https://claude.ai/artifact/UjtCdQiNicCkyGBZhhCREK

## To do (in build order)

- [x] 1. Suites and tags: tag cases, filter by suite, select or run a whole suite
- [x] 2. Promote to test case: not built in the artifact. The button belongs on the existing Voice Call Logs
         page (production calls live there). The test bench side is the intake, already covered by
         "Generate cases, from call history", which creates a draft case you approve.
- [x] 3. Spend cap that stops a run
- [x] 4. Seed per call: dropped. Conditions are chosen per case and fixed, strict replay is already exact,
         and a seed cannot control the agent's own replies. Repeats cover "how often does it fail".
- [x] 5. Flaky-case quarantine (excluded from the gate)
- [x] 6. Execution target choice: direct WebSocket, WebRTC, or a real Plivo phone call
- [x] 7. Customer termination rules (goal reached, max turns, stuck). Skipped, not needed for now.
- [x] 8. Jitter as a network condition
- [x] 9. Suite generation from the agent prompt and knowledge base
- [x] 10. Coverage map (what is and is not tested). Skipped, not needed for now.
- [x] 11. Triggers: CI on prompt or model change, nightly, canary replay. Skipped, not needed for now.
- [x] 12. Auto-improve loop (G5), suggest-only. Skipped, not built in the prototype.

## Done

- G1 replay in strict and script-driven modes
- G2 compare builds with release gate, judge rule check, pinned build snapshots
- G3 scenario customers with voices and behaviors
- G4 noise, second speaker, codec and loss, latency, per case
- Concurrent runs and single-call runs
- Tool mocking by selection
- Per-call log page
- Human review
- Case generation from call history and from a scenario, with draft approval

## Changed from the README on purpose

- Conditions and customer are set per case, not per run (no condition matrix).
- No per-case pass criteria: the evals decide.
- Unmocked tools run live instead of being blocked.
