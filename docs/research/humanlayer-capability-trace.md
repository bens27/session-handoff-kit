# HumanLayer Capability Assessment: Automatic Contract Blocked

Date: 2026-12-07. Target: HumanLayer CodeLayer with provider `codex`. Baseline: Phase 1 commit `04966f8`. This is a supported-interface inspection and fixture regression record, **not a live capability trace**. Phase 1 live/manual/UI acceptance is still pending. The reported external `LAUNCH.md` failure is not reproduced or used as integration evidence.

## Sources And Checked Scope

- Read the installed `orchestrate/references/launch-session.md` in full at `~/.humanlayer/riptide/plugins/riptide-humanlayer/0.2.0/skills/`. It documents task/workspace/host placement, `ready_for_launch`, asynchronous pickup and session-row status reads. It does not specify usage semantics, quiescence or uncertain-request recovery. Its `--dev` examples and permission defaults are not this adapter's policy.
- Executed local `humanlayer --version`: `0.40.0`. The earlier research recorded package version `0.40.7`; that package metadata was not rechecked. This record uses the executable's observed version, not an assumed match with the earlier runtime. No daemon/runtime build version was independently established in Phase 2.
- Executed `--help` for `api`, `api sessions`, `codelayer`, `api sync sessions`, `api sessions events list`, `api sync conversation-events`, `api sessions v2 continue`, `api sessions v2 create`, `api sessions interrupt` and `api durable-streams sessions`. These are interface-discovery observations, not executed host actions or response-schema guarantees.
- Read the existing manual adapter, probe, tests, `docs/humanlayer.md`, `docs/restart-recovery.md`, repository architecture in `SPEC.md`, and README's HumanLayer and Parallel workers sections. The optional personal `n-agentic-harnesses` guidance was absent; repository guidance supplied the architecture.

## Supported Interfaces Versus Required Guarantees

| Interface inspected | Supported surface observed | What remains unestablished |
| --- | --- | --- |
| `api sync sessions/tasks` | Exact-ID filtering and row limits; reused Phase 1 manual identity seam | Independent automatic successor attestation and a continuation identity safe for concurrent sessions on one task |
| `api sessions events list` | Required session ID, role filter, limit up to 1000 and offset | Per-call usage fields, occupancy rather than cumulative accounting, ordering, completion/reset semantics and lifecycle notification delivery |
| `api sync conversation-events` | Session/task filters, sorting, bounded row requests | Documented usage/event schema and a reliable completed-call feed; the existence of a conversation row is insufficient |
| `api sessions v2 continue` | Session ID, client message/event IDs, text and `queue`, `send`, `interrupt_and_send` intents | Same-session instruction consumption receipt, ordering against usage, retry/deduplication guarantees and lifecycle integration |
| `api sessions v2 create` | Optional session/event IDs; task, workspace, host, agent/provider, model, effort, fast mode and permissions fields | Idempotency and reconciliation after uncertain acceptance, full effective-source settings, source quiescence, history-free context and checkpoint adoption |
| `api sessions interrupt` | Session ID and optional message | A settled-source acknowledgement guaranteeing no overlapping execution before successor startup |
| `api durable-streams sessions` | `get-or-hydrate` subcommand exists | Safe read-only collection and lifecycle/usage semantics; hydration was not invoked |
| `codelayer` | Codex provider and model/effort/provider options | Native Codex hook/rollout compatibility; none may be inferred from provider name |

The installed reference and independently inspected executable help corroborate session creation and asynchronous status inspection only. Client-generated IDs are promising correlation inputs, not proof of idempotency or acceptance reconciliation. No absence of a primitive from the entire HumanLayer product is claimed: the required contract is unavailable to this integration from the supported evidence inspected.

## Implemented Assessment And Probe

`humanlayer_adapter.py capabilities --root ROOT --task-id TASK` returns format 1 JSON with separate `manual`, `observation`, `automatic_transition` and `operations` groups. It uses at most the existing two exact-ID metadata queries, two rows each, 20 seconds per query and a 1MB response-read bound per query. This is a response-read bound, not a hard bound on CLI temporary-file disk output. It neither polls nor reads daemon logs, hydrates streams, sends instructions, launches sessions, writes ledger state or enables automatic hooks. `outcome: assessed` and exit 0 mean the assessment completed, not that an operation is enabled. Manual availability means the identity/environment prerequisite passed; normal authorization, checkpoint and hold checks still apply when an operation is requested.

Missing, expired, malformed, ambiguous or contradictory manual evidence yields per-operation refusals. Unknown usage is `null`, never zero. There is intentionally no importable automatic capability assertion: host-shaped `capabilities`, `usage` or `lifecycle` claims in metadata and request JSON cannot self-certify live provenance. `HANDOFF_AUTO=1` cannot enable this adapter. The assessment always reports observation and automatic transition unavailable until supported collectors and their contracts are separately implemented and proven.

`python3 tests/probe_humanlayer.py capabilities --help` documents required root/task/session/workspace/host bindings, evidence output, recorded model/time/cost limits, explicit `--live --disposable-task` opt-in or `--fixture-only`, and collection bounds. Use `null` as workspace ID only for a task without a workspace. `--limits` records limits, it does not enforce a spending cap. Never use the active implementation session as a probe source.

The mode deliberately stops at a diagnostic: after validating manual metadata and exact disposable-task identifiers, it exclusively creates a private evidence file with `outcome: blocked`, `reason: host-contract-unavailable`, `live_trace_proven: false` and zero collected calls/events/instructions, and exits 1. Existing evidence cannot be overwritten or upgraded from fixtures. Even with live opt-in the evidence level is `metadata-only-not-live-trace`, not live capability proof. The intended one-call/one-lifecycle/one-instruction collector is **not implemented**, because its required semantics have not been established. A timeout or failure never sends, launches or retries anything.

## Exact Upstream Dependencies

Before Phase 3, obtain a supported CodeLayer/Codex usage/lifecycle contract specifying session ID, completed-call ID and ordering, last-call input/output occupancy, model/window provenance, compaction/reset and replay rules, plus a supported instruction transport with correlated consumption evidence. A public event response example alone does not establish those semantics. Then implement a bounded collector and retain the authorized disposable-task correlation trace. No approved disposable task was supplied or used in this implementation; there was no live collection.

Before Phase 4, additionally obtain supported independently observed source/successor identity and continuation scope, complete effective launch settings, source-quiescence and worker/process inventory guarantees, history-free minimal-prompt launch semantics, durable request correlation, and documented uncertain-outcome reconciliation/idempotency. Preserve the checkpoint and unknown outcome; never infer a second create request is safe from a timeout.

Phases 3-5 remain blocked and conditional. No host event fixture, ingestion signature, launch request adapter or status reconciliation interface is concretized from this evidence. Next actionable step: ask the HumanLayer maintainers for these documented contracts (especially last-call usage/reset and ordered instruction consumption), not for a guessed endpoint, then rerun the Phase 2 contract work before implementing pressure notices.

## Verification Record

- Red: `/tmp/handoff-phase1-venv/bin/python -m pytest -q tests/test_humanlayer_adapter.py -k capabilities`: 2 failures for missing adapter CLI operation. Green after assessment implementation: 2 passed, 3 subtests passed.
- Red: `/tmp/handoff-phase1-venv/bin/python -m pytest -q tests/test_humanlayer_adapter.py -k capability_probe`: 1 failure for missing probe mode. Green after probe implementation: then-current adapter suite, 14 passed, 8 subtests passed.
- Final affected check: `/tmp/handoff-phase1-venv/bin/python -m pytest -q tests/test_humanlayer_adapter.py tests/test_runtime_activation.py`: 36 passed, 11 subtests passed in 22.14s. This includes the final assertion exercising live-opt-in flags against the fake host and verifying they still cannot establish live provenance; this is not a live invocation.
- `python3 tests/verify-packaging.py`: ALL PACKAGING CHECKS PASSED. `python3 tests/probe_humanlayer.py capabilities --help` and `git diff --check` passed.
- These checks use isolated fixtures/temporary profiles. No global hook activation, native trust change, session launch/transition, host-setting mutation, commit or push occurred. The pre-existing `.gitignore` change remains untouched.
