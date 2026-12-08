# HumanLayer Manual Continuation Acceptance

Status: live and human verification pending. No live source/successor pair was launched or transitioned during implementation. Fixture-only results are not live acceptance.

## Available Evidence

- Read directly: installed HumanLayer launch-session reference and CLI help for read-only `api sync sessions`/`tasks`. Bounded authenticated queries matched the host-injected implementation session with a running CodeLayer/Codex row and intended host/root. The task independently supplied workspace identity; the session row omitted it.
- Deterministic tests use isolated HOME/state and a fake authenticated-API-shaped CLI. Exact-resume regressions execute the real local protocol. These prove local behavior, not host fresh-context semantics.
- Read directly: comms report `msg_qpvs4ilwtg5ruvuk23tnfelrsy`. Its first filesystem read of `LAUNCH.md` returned ENOENT in another project's Claude-to-Codex continuation; the agent recovered from supplied conversation and `coordination.md`. The reporter explicitly did not establish a ledger-dispatch defect. No matching kit source reference was found before adding this report to documentation; no unrelated host/native-handoff fix is included.

## Required Live Record

Follow `docs/humanlayer.md` with one disposable source and one manually opened successor, at most two sessions total. Record host/CLI versions, model, effective launch settings, supported cost/time limits (or their absence), current authorization and settled background work. Retain a redacted source baseline and `probe.json.result.json`; keep raw private IDs and sensitive content out of this public record.

- [ ] Authenticated save in the disposable source.
- [ ] Source stopped; exactly one same-task/worktree CodeLayer/Codex successor manually opened.
- [ ] Exact preparation, recorded verification and acknowledgement checked by the probe.
- [ ] Expected output and protected-file hash checked by the probe.
- [ ] Launch evidence reviewed: successor did not inherit old conversation.
- [ ] HumanLayer UI reviewed: saved and resumed are understandable and distinct.

Until these checks pass, the manual milestone is not complete. Automatic pressure protection and automatic replacement are outside Phase 1.
