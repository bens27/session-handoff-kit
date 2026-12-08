# HumanLayer CodeLayer/Codex: Manual Only

Phase 1 implements on-request save and manual exact continuation. Live/UI acceptance is pending; automatic context protection is unavailable. Do not install native Codex hooks as a substitute for CodeLayer integration.

## Identity And Setup

Use the complete skill folder or checkout, Python 3 and the authenticated `humanlayer` CLI. No hook activation or trust changes are required. Follow [the agent branch](../skills/session-handoff/branches/humanlayer.md) for request JSON and commands.

Each operation compares host-injected `HUMANLAYER_SESSION_ID`, unexpired `HUMANLAYER_SESSION_EXPIRES` and `RIPTIDE_DAEMON_EXPECTED_IDENTITY.hostId` with fresh `humanlayer api sync sessions` and `tasks` queries. Queries use exact ID filters, a two-row limit, a 20-second timeout and a 1MB response-read bound. The current row must be running CodeLayer/Codex on the intended task/host and accessible canonical worktree. Workspace identity comes from the task row (including null for tasks without a workspace), not an omitted session workspace. This cross-check is not protection against a same-user process deliberately forging environment or the host CLI. IDs copied from prose are insufficient.

The adapter derives a session-specific terminal and binds `HANDOFF_SESSION_ID` only in child processes with automatic transitions disabled. It never manufactures `CODEX_THREAD_ID`. Conflicting inherited native/kit identity refuses the operation. Manual binding is not evidence for automatic adoption.

## Save And Continue

`code: saved` returns the authenticated exact path and minimal continuation prompt, not a launched or resumed successor. Settle background work and stop source work. Manually open one fresh same-task/worktree CodeLayer/Codex session without transferring old conversation history, then send the returned request as current authorization. The successor checks its independently observed identity, source task/host/root and authenticated publication before dispatch and `resume --exact`. Recorded verification must pass before acknowledgement. Read complete output before continuing Next steps.

Holds, pending automatic intents, live foreign owners and fingerprint validation retain their existing policy. Untrusted publication, wrong root, missing/expired identity or same source/successor ID leaves the checkpoint recoverable. Preserve checkpoint and intent evidence; do not remove it to retry. Closed-target repeat delivery reports `target_closed` without body. Lost output after acknowledgement requires explicit transfer reconciliation. No fallback to transcript handoff, `agents_restart`, terminal typing or a standalone runner is provided.

## Disposable Manual Probe

The probe only records/checks evidence; it never launches sessions. Use an explicitly authorized disposable task, at most two sessions total and one manually opened successor. Record the model and supported cost/time limits before running; a session bound is not a spend cap. `--limits` records limits (or explicitly unavailable), not enforces them. Never use an active implementation session as a test source.

Create `protected.txt` with fixed content and leave `expected.txt` absent in the disposable source, then run:

```sh
python3 tests/probe_humanlayer.py manual --stage start --root /absolute/disposable-worktree --task-id TASK --record /private/probe.json --live --disposable-task --protected protected.txt --expected-output expected.txt --expected-text continued --limits 'Record supported host cost/time limits, or unavailable'
```

Request a save whose Next steps writes exactly `continued` to `expected.txt` without changing `protected.txt`. Retain the exact saved path, stop source work, manually open the one fresh successor and send only the exact continuation request. After authorized continuation run in the successor:

```sh
python3 tests/probe_humanlayer.py manual --stage check --root /absolute/disposable-worktree --task-id TASK --record /private/probe.json --live --disposable-task --checkpoint /exact/saved-checkpoint.md
```

The sealed private baseline checks authenticated publication, exact authoritative path, source/distinct-successor identity, sealed preparation/verification/acknowledgement, expected output and protected-file hash. `RECORD.result.json` retains results and outstanding manual checks. Failed checks preserve checkpoint and evidence and never create replacement sessions. `--fixture-only` cannot be upgraded to live evidence. Review launch evidence for no inherited history and the UI for understandable saved/resumed status, then retain a redacted record in `docs/research/humanlayer-manual-continuation.md`.

## Capability Limits

| Capability | Phase 1 support |
| --- | --- |
| Explicit save and read-only retrieval | Implemented; fixture tested |
| Exact authorized continuation in a manually opened distinct session | Implemented; live/UI acceptance pending |
| Last-call usage, lifecycle hooks and pressure instruction delivery | Not implemented or proven |
| Automatic launch, source quiescence, effective settings preservation and uncertain-request reconciliation | Not implemented or proven |

Read-only host discovery confirmed current CodeLayer/Codex session and task workspace/root metadata; it was not a continuation probe. The reported missing `LAUNCH.md` read has no matching reference in kit skills, tests, docs, README or SPEC. It remains an external observation, not a confirmed Phase 1 defect or reason to add that file.
