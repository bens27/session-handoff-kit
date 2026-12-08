# HumanLayer CodeLayer/Codex: Manual Only

Phase 1 implements on-request save and manual exact continuation. Live/UI acceptance is pending; automatic context protection is unavailable. Do not install native Codex hooks as a substitute for CodeLayer integration.

## Identity And Setup

Use the complete skill folder or checkout, Python 3 and the authenticated `humanlayer` CLI. No hook activation or trust changes are required. Follow [the agent branch](../skills/session-handoff/branches/humanlayer.md) for request JSON and commands.

Each operation compares host-injected `HUMANLAYER_SESSION_ID`, unexpired `HUMANLAYER_SESSION_EXPIRES` and `RIPTIDE_DAEMON_EXPECTED_IDENTITY.hostId` with fresh `humanlayer api sync sessions` and `tasks` queries. Queries use exact ID filters, a two-row limit, a 20-second timeout and a 1MB response-byte bound enforced during pipe reads, without spooling arbitrary output to disk. The current row must be running CodeLayer/Codex on the intended task/host and accessible canonical worktree. Workspace identity comes from the task row (explicit null for tasks without a workspace); an omitted workspace field is unknown and refuses binding. This cross-check is not protection against a same-user process deliberately forging environment or the host CLI. IDs copied from prose are insufficient.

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

## Capability Assessment

Read-only inspection is available independently of manual dispatch:

```sh
python3 skills/session-handoff/hooks/humanlayer_adapter.py capabilities --root /absolute/worktree --task-id TASK
python3 tests/probe_humanlayer.py capabilities --help
```

The assessment separates manual identity prerequisites from observation and automatic-transition capabilities, with per-operation refusal reasons and bounded evidence references. `outcome: assessed` (exit 0) means inspection completed, not automatic support or successful continuation. Manual availability does not bypass authorization, publication or hold checks. Unknown usage is `null`, never zero; metadata claims and `HANDOFF_AUTO=1` cannot enable automatic capabilities. No ledger writes, instruction sends, launches, hydration, log scraping or host-setting changes occur.

### Opt-In Snapshot Collection

The adapter's explicit collection flag adds context/settings snapshots and a latest-event projection. Bind it to the independently observed current session, workspace and host; use `null` only for an explicitly workspace-less task:

```sh
python3 skills/session-handoff/hooks/humanlayer_adapter.py capabilities --root /absolute/worktree --task-id TASK --collect-snapshots --session-id SESSION --workspace-id WORKSPACE --host-id HOST
```

The normal assessment does not read events. Collection uses the same two metadata queries, then one `humanlayer api sync conversation-events --session-id SESSION --limit 6 --sorts '{"field":["created_at"],"direction":"desc","nulls":"last"}'`. There is no polling or retry. Every query has a 20-second deadline and a 1,000,000-byte response limit; on timeout/overflow the adapter terminates its own query process group on POSIX. This implementation is tested on the installed macOS host; Windows pipe-selector support is not established.

`snapshots.context` contains validated host-reported `context_window_tokens`, `context_window_limit` and `is_compacting`, not normalized last-call occupancy. Missing/malformed values remain null; `available` is false if required context fields are unknown or the reported count exceeds the limit. Settings retain observed agent/provider/model/resolved-model/effort/permissions/fast-mode fields, with `unavailable_fields` rather than inferred defaults. An explicit valid zero count or false flag is retained as reported, not inferred from missing data.

Event evidence is a whitelist of IDs, task/session binding, event type/role, tool linkage/name, token/run-index fields and timestamps. It excludes conversation content, tool arguments/results, account identifiers and cumulative `model_usage`. Missing or invalid token fields remain null. Foreign, missing/overlong/duplicate event identities, malformed responses and excessive rows make events unavailable without retaining suspect rows. Event-query failure retains the valid session snapshot as `snapshots.outcome: partial`; the adapter assessment still exits 0 to mean assessment completed. These separately read snapshots are not atomic and `observed_at` is the collector's clock, not a verified usage-freshness timestamp.

To retain private evidence on a designated disposable task, run from that source's own host-injected environment while it is running:

```sh
python3 tests/probe_humanlayer.py capabilities --root /absolute/disposable-worktree --task-id TASK --session-id SESSION --workspace-id WORKSPACE --host-id HOST --record /private/new-evidence.json --limits 'Record model and supported time/cost limits, or explicitly unavailable' --live --disposable-task
```

The probe exclusively creates a mode-0600 file and refuses existing output or final symlinks before querying. `outcome: observed` / exit 0 means the snapshot reads completed, even if individual fields are unavailable; `partial` / exit 1 preserves the session snapshot and bounded event failure diagnostic. Binding/identity failures exit 1 without creating a record. The result separately counts session snapshots and persisted conversation events; completed-call, lifecycle and instruction counts remain zero. `live_trace_proven` is always false, including with `--live`. Those flags authorize read-only collection, not an attestation of the CLI's authenticity or permission to send a message. `--fixture-only` remains explicitly labeled and cannot overwrite or upgrade an earlier record. No disposable live probe was run for this implementation slice.

Automatic pressure and transition availability remain false, and `observation.occupancy_tokens` remains null even if snapshots contain numeric usage. A controlled call/nonce-delivery experiment and verified last-call/reset/order semantics are still required. See the [capability evidence and exact next experiment prerequisites](research/humanlayer-capability-trace.md) before attempting further integration.

## Capability Limits

| Capability | Current support |
| --- | --- |
| Explicit save and read-only retrieval | Implemented; fixture tested |
| Exact authorized continuation in a manually opened distinct session | Implemented; live/UI acceptance pending |
| Read-only capability assessment and opt-in bounded snapshot collector | Implemented; fixture tested, not live capability proof |
| Last-call usage, lifecycle hooks and pressure instruction delivery | Unavailable: host context gauges exist, but call/reset/order and consumption semantics remain unproven |
| Automatic launch, source quiescence, effective settings preservation and uncertain-request reconciliation | Unavailable: upstream transition contracts required; creation help alone is insufficient |

Read-only host discovery confirmed current CodeLayer/Codex session and task workspace/root metadata; it was not a continuation probe. The reported missing `LAUNCH.md` read has no matching reference in kit skills, tests, docs, README or SPEC. It remains an external observation, not a confirmed Phase 1 defect or reason to add that file.
