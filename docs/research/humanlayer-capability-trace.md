# HumanLayer Capability Evidence: Claude Bridge And CodeLayer Surfaces

Date: 2026-12-07. Target: HumanLayer CodeLayer with provider `codex`. Initial baseline: Phase 1 commit `04966f8`; latest live-proof baseline: collector commit `66e76a4`. This record contains supported-interface inspection, fixture regressions and a successful bounded live manual save/continue proof, **not a completed automatic capability trace**. Independent Phase 1 UI/history-fidelity review remains pending. The reported external `LAUNCH.md` failure is not reproduced or used as integration evidence.

## Executed Disposable Target Proof (2026-12-07)

After collector commit `66e76a4`, the user authorized proactive practical target proof. The disposable setup gate was satisfied and executed, rather than left as a hypothetical prerequisite. See [the retained live manual record](humanlayer-manual-continuation.md) for redacted launch settings, versions, limits, receipt hash and acceptance boundaries. Full private bindings are in task artifact `05-live-target-proof.md`; `06-live-receipt-summary.json` retains a redacted result.

One new independent disposable Git working tree and one workspace-less freeform task were created without commits, copied secrets or setup hooks. The source and sole successor used fixed client-generated IDs and explicit CodeLayer/Codex, `gpt-6.1-sol`, medium effort, fast mode false and the observed bypass permissions, preserved under current user authorization. Both actual host rows matched those settings. Source quiescence was checked through fresh idle status, a completed matching tool call/result and later final report before successor creation. No automatic transition path, speculative clear, uncertain-create retry or extra session was used. Neither launch API exposed a hard time/cost cap; the recorded 240-second coordinator observation/interrupt deadline was operational, not a billing guarantee, and was not reached.

**Observed live result:** authenticated source save, then a distinct same-task/root/host successor's exact preparation, recorded verification, acknowledgement and expected output with protected bytes unchanged. The existing live manual probe reported all nine checks true. A separate coordinator verifier reloaded the actual checkpoint/output/receipts, matched settings and source ordering, and confirmed exactly two sessions, both idle. The successor's persisted initial event exactly matched its minimal sent prompt without the continuation nonce; the nonce came from the acknowledged checkpoint. This is real target save/continue evidence, not a fixture claiming host provenance.

Actual source in-turn pre/post snapshots were both **14,149 / 258,400**, not compacting. Its later idle row reported **14,424** tokens. The successor's in-turn snapshot was **16,905 / 258,400**, not compacting; its final idle row reported **19,913**. Resolved/native identity values remained null, as did inspected event token counts. These observations establish that the implemented collector runs against the actual target and the host gauge updates; they do not establish its last-call formula, completed-call identity or reset/replay ordering. The collector correctly kept automatic capability and self-certified live-trace flags false.

The source and successor initial instructions were ordinary explicit session launches. No queued-message pressure instruction or lifecycle subscriber was tested. Current user-authorized checkpoint consumption is proven for this pair; ordered automatic pressure delivery is not. Phase 2's call/usage/lifecycle gate and Phases 3-5 therefore remain incomplete. Phase 1's machine receipt journey now passes, while independent UI/history-fidelity review remains pending. The implementation session was neither a source nor transitioned; no global hooks/config/trust/permissions, installed runtime or product behavior changed, and no commit/push or `.gitignore` edit was made.

## Read-Only Collector Build Slice (2026-12-07)

Implemented the smallest next step identified by the concrete recheck below, not Phase 3 or a successful live contract. `humanlayer_adapter.py capabilities --collect-snapshots` now captures validated context/settings fields from the already-bound session row and one bounded latest-event projection. Normal assessment remains metadata-only; collection additionally requires explicit matching session/workspace/host IDs and the exact canonical task worktree. A missing task workspace field is unavailable, not equivalent to an explicit null workspace. Existing current-session expiry, host, running CodeLayer/Codex and conflicting-native-identity checks remain effective.

The implementation uses only the previously executed supported shapes: exact comparison-object filters for session/task IDs and `api sync conversation-events --session-id ... --limit 6 --sorts '{"field":["created_at"],"direction":"desc","nulls":"last"}'`. Maximum: two metadata queries with two rows each and one event query with six rows; 20 seconds and 1,000,000 response bytes per query. Pipe reads enforce the byte bound before parsing, with no raw-output spool. Timeout/overflow terminates the adapter's own query process group on POSIX. There is no polling, retry, mutation, stream hydration or log scraping. Windows pipe-selector support remains unestablished; regressions ran on macOS.

| Evidence retained | What it does not establish |
| --- | --- |
| Nonnegative context gauge, positive reported window and boolean compacting flag; malformed/missing fields null | Last completed-call occupancy, a verified formula/window provenance, freshness or reset semantics |
| Observed agent/provider/model/resolved-model/effort/permissions/fast-mode values, with unavailable fields named | Complete effective launch settings or preservation across a successor |
| Event IDs, exact session/task binding, type/role, tool linkage/name, timestamps, nullable token/run-index fields | Ordered model-call completion, lifecycle delivery or instruction consumption |

Conversation text, tool arguments/results, account identifiers and cumulative `model_usage` are not persisted or echoed by the projection. Invalid, duplicate, overlong or foreign event identities discard all event rows. Event-query failure retains only the valid session snapshot and a fixed bounded diagnostic. Snapshots are separately read, not atomic; `observed_at` is the collector's clock rather than a usage-freshness guarantee. Numeric event usage, when present, still cannot turn snapshots into call proof. `observation.occupancy_tokens` stays null and every automatic operation stays unavailable.

`tests/probe_humanlayer.py capabilities` now records `observed` snapshots (exit 0) or `partial` collection (exit 1) in a newly/exclusively created mode-0600 file. Existing files and final symlinks are refused before querying. Binding/identity failures do not create evidence. Reports count session snapshots and projected conversation events separately; completed calls/lifecycle events/instructions remain zero and `live_trace_proven` remains false. Fixture records explicitly say `fixture-only`; even fixture input invoked with live flags says only `host-snapshots-not-live-contract-proof`. Flags cannot authenticate the host CLI or upgrade evidence. No live disposable collector run was performed for this build slice.

### Executed Build Verification

- Snapshot regression first failed because collection CLI flags did not exist, then passed after the adapter implementation. The probe regression next failed with the former `host-contract-unavailable` refusal, then passed after capture replaced unconditional refusal.
- Review-driven red/green: an overlong event ID previously survived binding but became null in the projection; it now refuses the event batch. A missing task workspace field previously matched explicit null; it now refuses identity binding. Both targeted regressions were observed failing, then passing.
- Expanded CLI regressions cover default no-event-read behavior, all explicit bindings before event reads, missing/invalid values, contradictory count/window, forged numeric usage not enabling automation, foreign/duplicate/malformed/excessive event rows, response overflow/timeout/nonzero exit/malformed JSON without retry, private partial evidence, symlink refusal and no ledger writes. Fixtures use an isolated HOME/worktree and fake host executable; none of these are live CodeLayer acceptance.
- `/tmp/handoff-phase1-venv/bin/python -m pytest -q tests/test_humanlayer_adapter.py tests/test_dispatch.py tests/test_resume_cli.py tests/test_protocol.py tests/test_identity.py tests/test_worktree_holds.py tests/test_runtime_activation.py`: **488 passed, 568 subtests passed in 152.60s**.
- `python3 tests/verify-packaging.py`: **ALL PACKAGING CHECKS PASSED**, including package construction and isolated configuration round trips. `python3 tests/probe_humanlayer.py capabilities --help` and `git diff --check` passed.
- Final review added a nested malformed-response case; no further production change was needed. Final adapter rerun: **23 passed, 29 subtests passed in 29.72s**. SHA256 comparisons confirmed the built standalone archive contains the exact reviewed adapter, HumanLayer branch and runtime reference, with no Python caches. Final `git diff --check` passed. No actual credentials or unprojected conversation/tool content were introduced in the build-slice diff; synthetic `SECRET` values are regression canaries only.

### Exact Next Live Experiment Gate

Designate an explicit disposable task/workspace/host/canonical root and source session with its own unexpired host-injected environment. Establish explicit agent/provider/model/effort/fast-mode/permissions and record supported hard cost/time limits or their absence; neither the implementation session's settings nor inactivity shutdown supplies that authorization. Collection requires the source to be running under the existing identity gate; it is not an external idle-session observer. First retain a private pre-snapshot, then, only under separate authorization, send at most one bounded nonce instruction through the independently confirmed queued-message transport. Retain the matching persisted response/events and post-snapshot. An uncertain send stops for reconciliation, never blind retry. No sender or lifecycle subscriber is implemented by this slice.

The trace must still demonstrate completed-call binding, last-call versus cumulative semantics, compaction/reset/replay order and actual same-session instruction consumption. If one bounded trace cannot establish those semantics, seek the exact source/maintainer contract; do not infer them from field names. No successor is needed for this observation experiment. A later transition experiment remains capped at two sessions total/one successor and must preserve Q3A's distinct HumanLayer successor, not Claude's same-wrapper clear. Phase 1 live/UI and Phase 2 live correlation remain unchecked; Phases 3-5 remain conditional. No send, session launch/transition, global setup/hook/trust/permission change, installed-source edit, commit or push occurred; the pre-existing `.gitignore` edit is preserved.

## Concrete Recheck (2026-12-07)

This section supersedes the earlier conclusion that obtaining new upstream contracts is the only actionable next step. The earlier pass inspected help but missed actual context fields and a newer installed Claude integration. Automatic CodeLayer support remains unproven, not demonstrated impossible. No runtime code changed in this recheck.

### Baseline Mismatch And The Actual Claude Mechanism

The task branch is at `574ff8c`; its merge base with the main checkout is `2509edf`. The main checkout at `/Users/bens/Development/session-handoff-kit` is at `1f1a841` and contains G54/G55 work absent from this branch. The installed `/Users/bens/.claude/skills/session-handoff` resolves to `/Users/bens/.agents/skills/session-handoff`. Its `hooks/handoff_launch.py` is byte-for-byte SHA256-equal to the main checkout's module. No merge, deployment or edit to either installation occurred.

Read directly:

- Main `README.md:430`: Claude runs through the Agent SDK; native Claude identity changes after clear, while `HUMANLAYER_SESSION_ID` remains the wrapper identity. This is the documented Claude contract, not an observed CodeLayer contract.
- Installed `handoff_identity.py:295`: `HOST_IDS` chooses explicit terminal, AgentsRoom, HumanLayer session, Herdr, then process. HumanLayer scope is `humanlayer-<HUMANLAYER_SESSION_ID>`, not task ID. Commit `bc921dd` introduced this G54 seam.
- Installed `handoff_launch.py` read fully: sealed launch slot and fixed-step runner; `write` at line 121, `run` at line 415, `_queue` at line 533, `_fire` at line 604, `turn_owed` at line 710, and `queue_turn` at line 730. Commit `dc1a05b` introduced the slot; `8c4d29c` introduced HumanLayer queueing; `5e7797e` separated clear from the successor's turn starter.
- Installed `context_watch.py:1114`: `run_launch` uses the native hook session ID, an at-most-once latch and a bounded child. `queue_launch_turn` at line 1162 runs after context delivery. Installed `handoff_protocol.py:693` selects the HumanLayer transition when automatic mode is authorized.
- Local `~/.claude/settings.json` actually registers the installed watcher for `SessionStart`, `PostToolUse`, `UserPromptSubmit`, `Stop` and `SubagentStart`. Registration alone is not execution proof; the transcript evidence below supplies execution evidence.

The newer Claude lifecycle is concrete:

```text
Claude transcript last-call usage -> native PostToolUse hook -> additionalContext notice
agent save -> authenticated checkpoint + sealed launch slot for HumanLayer wrapper ID
queued-messages create --session-id WRAPPER --text /clear
native Claude SessionStart(clear), same wrapper ID but different native session
launch runner -> prepare / verify / acknowledge -> checkpoint context flushed
queued-messages create --session-id WRAPPER --text "Continue launch <id> ..."
UserPromptSubmit hook -> already-delivered status or bounded launch fallback
```

Queueing only `/clear` first matters: the source implementation records that HumanLayer merges queued messages, so queueing a turn starter beside clear made it clear arguments instead of a new turn. The code also warns against `sessions continue` because it resets model/permissions. Those are checked source/document claims, not newly reproduced host behavior. The queued-message CLI's `create --help` independently confirms `--session-id`, optional `--message-id` and `--text`; no mutation was invoked.

Reusable seams are the authenticated publication/resume protocol, pure pressure policy, sealed launch data and once-only delivery discipline, and an existing supported queued-message transport. This is **not** permission to copy the whole newer module: its slot is bound to the old HumanLayer wrapper, whereas approved Q3A creates a distinct wrapper successor. Its native-hook session identity, worker inventory and clear/reset assumptions need adapter-specific treatment. No approved spec or design decision changed.

### Observed Claude Pressure, Save And Fresh Continuation

Read-only host queries linked native Claude producer `a7628158-e81b-49b6-b21a-2be58f0afd84` to HumanLayer session `01a24e22-fc9e-7766-8f1f-b4166247c108`, and native successor `37808821-432a-4639-8fd4-2dc5c078a416` to HumanLayer session `01a252d8-078a-71aa-a99a-71645672e459`. Both rows name task `01a24961-5eae-7550-adec-556bab0efe35` and the same `bigsky-test-tooling-lywr` worktree. Their native transcripts exist under `~/.claude/projects/-Users-bens--humanlayer-workspaces-bigsky-test-tooling-lywr/`.

Exact transcript references, read without executing their commands:

- Producer `a7628158-e81b-49b6-b21a-2be58f0afd84.jsonl:532`: successful `PostToolUse` hook output reports about 140,512 tokens against a 140,000 threshold, including pending allowance. Line 533 records the matching `hook_additional_context`. This proves real host hook execution and instruction insertion, not just configuration or a skill-list mention.
- Producer line 562: save result is `outcome: saved`, checkpoint ID `1581e96a73d779c1a84dc6a47f7af2a71c1f1bde246269f42c8e63701cb21d6d`, exact checkpoint basename `20261207-000924-bigsky-test-tooling-round2-1581e96a73d7.md`, and transition kind `clear`.
- Producer line 579: Stop reports saved and says to type clear/resume because there is no tmux pane to clear automatically. This particular historical source did not demonstrate the newer queued-clear bridge.
- Successor `37808821-432a-4639-8fd4-2dc5c078a416.jsonl:28`: a new round's initial prompt asks it to continue from the checkpoint/state files, not a copied source transcript. Line 49 requests that exact checkpoint; line 56 loads the installed handoff skill. It then continues the assigned work.
- Important limit: successor line 67's dispatch result is `not_lifecycle`, with no execution authorization or identity, and the inspected transcript contains no successful formal resume/acknowledgement command. The agent's later prose says it resumed, but that is not a receipt. This is evidence of fresh-session checkpoint-based work recovery, **not** acceptance of Phase 1 or proof of the newer automatic launch path. Both wrapper lineage fields are null; the original launch request was not recovered.

The native scan was bounded to five latest top-level transcripts in each of three already identified Claude project folders, at most 2 MB per file. Seven files existed and were scanned; all were below 2 MB. A second same-day Claude transcript independently contained real early-warning hook output and additional context. Skill listings containing trigger words were excluded from execution claims. No daemon logs, provider credentials or broad historical transcript search were used. A six-row query of this producer's persisted queued messages returned no rows; absence of retained rows does not disprove earlier delivery.

### Actual CodeLayer API Evidence

Executed authenticated read-only queries, not only `--help`. The session/task under investigation was not interrupted, sent a message, saved or transitioned. Its metadata is discovery evidence only, not a disposable live acceptance run.

`humanlayer api sync sessions --task-id 01a2531a-e505-7c26-916f-f77c2ebd3898 --limit 12` returned five CodeLayer/Codex sessions. Rows include:

| Field group | Actual result | Consequence |
| --- | --- | --- |
| Context | `context_window_tokens`, `context_window_limit`, `is_compacting` | A host context gauge exists; declaring telemetry absent was premature |
| Example idle session | `01a25320-da9b-722a-a50a-0a30c8d62827`: 98,275 / 258,400, not compacting | Candidate occupancy signal, not yet correlated to a completed call |
| Launch settings | `coding_agent=codelayer`, `provider=codex`, `model=gpt-6.1-sol`, `effort=medium`, `fast_mode=false`, `permissions_mode=bypass` | These settings are observed rather than missing/defaulted; complete effective-setting semantics remain to check |
| Native identity | `coding_agent_session_id=null`, `resolved_model=null` | Cannot reuse native Codex thread identity or infer a resolved model |
| Accounting | Separate `model_usage` object with per-model input/output/cache totals | The context gauge is distinct from cumulative accounting; neither its exact formula nor reset/order semantics follow from the name alone |

The example session's cumulative model buckets include 723,968 cached input tokens for one model and 7,845,376 for another, plainly different from its 98,275 context gauge. This rules out blindly using cumulative totals as that gauge; it does not independently establish last-call occupancy.

`api sessions events list --session-id <example> --role assistant --limit 3` and `api sync conversation-events --session-id <example> --limit 6` with descending creation sort returned real rows. The common schema has `id`, `session_id`, `coding_agent_event_id`, `event_type`, `role`, tool-call/result linkage, `input_tokens`, `output_tokens`, `run_index`, `created_at`, and `updated_at`. All inspected token/run-index values were null, including the latest assistant message and thinking rows. The API event IDs order persisted conversation events; they are not established completed model-call IDs. No current snapshot field ties its context gauge to one of these events. CodeLayer's native session ID is also null on these rows.

Correct supported filter/sort shapes were established by execution:

```json
{"type":"comparison","field":["id"],"operator":"eq","value":"SESSION_UUID"}
```

```json
{"field":["created_at"],"direction":"desc","nulls":"last"}
```

The first sort attempt used a string field and omitted `nulls`; the CLI rejected it before collection. The first Claude filter used a tuple instead of a comparison object and was also rejected. Corrected bounded reads succeeded. These failures are CLI-input corrections, not missing host capabilities.

### Runtime, Source And Launch-Safety Inspection

- Executable `humanlayer --version`: **0.40.0**; installed npm package and native optional package pin: **0.40.7**. Both values are real and must remain distinct. Application `Contents/Info.plist` reports **0.203.1**; that is installed app metadata, not an independent measurement of the running daemon binary.
- Read the CLI's JavaScript shim and package manifest fully. The shim forwards argv/environment to a native binary; it does not contain CodeLayer's implementation. App Resources contains `bin/riptided` and no loose JavaScript sources in the checked resource tree. No HumanLayer/CodeLayer source checkout was located in the checked local development roots or managed repos. This is a scoped source-search result, not proof source is unavailable elsewhere. No binary decompilation or daemon-log scraping was performed.
- Inspected `api sync v2 sessions/conversation-events --help`: bounded row reads, not a documented push lifecycle subscription. `durable-streams sessions get-or-hydrate` remains uninvoked because it may hydrate state. Conversation persistence is not yet an ordered completed-call notification channel.
- `api sessions v2 create --help` exposes explicit session/event IDs, task/workspace/host, agent/provider/model/effort/fast-mode/permissions. `v2 continue` exposes client message/event IDs and queue/send/interrupt-and-send intents. Existing `sync sessions` can query a client-generated ID after an uncertain create. That is a concrete reconciliation candidate, not proof of deduplication or proof that a missing row permits retry. Never blindly retry.
- Newly checked `humanlayer automation run --help` documents a Cloud-visible session in the current checkout, `--use-task`, model/provider/effort, metadata output, `--shutdown-on stop|inactivity`, inactivity duration and failure policy. It does **not** expose a permissions-mode flag, wall-clock deadline or cost ceiling. Inactivity shutdown is not a hard run-time cap. Do not substitute this command for the approved same-task/workspace host launch without establishing effective permissions and placement.
- No disposable task/worktree was designated or launched. A safe future probe must bind exact task/workspace/host/root first, explicitly choose CodeLayer/Codex/model/effort/fast-mode/permissions, record supported limits or their absence, allow no more than two sessions/one successor, send only one bounded instruction, and preserve unknown launch outcomes without retry. New-session creation help has no environment override for proving hook/automatic-mode settings. No source probe settings were inferred from this implementation session's `bypass` mode, and no bypass permission was requested or granted.

### Revised Barrier Assessment And Smallest Executable Next Step

| Earlier concern | Rechecked status |
| --- | --- |
| No working HumanLayer transport in kit | Incorrect for current installed Claude kit: queued-message bridge and sealed adoption exist on newer main |
| No host context data | Incorrect: actual session rows expose context/window/compacting fields |
| Launch settings unavailable | Overbroad: the selected fields are populated in observed rows; completeness/inheritance still unproven |
| No reconciliation path | Overbroad: client IDs plus exact-ID reads provide a candidate; uncertain absence and duplicate semantics still unproven |
| CodeLayer completed-call occupancy/reset/order and instruction consumption | Real remaining evidence gap: snapshots lack call binding, inspected event token fields are null, no controlled send/consume trace exists |
| Claude clear works unchanged for approved target | Not established: Claude hooks/native identity and same-wrapper clear do not satisfy distinct-HumanLayer-successor Q3A |

The immediate next implementation is a **read-only bounded collector**, not another hard-coded refusal and not an automatic launcher. Extend `tests/probe_humanlayer.py capabilities` to retain the observed session context/launch fields and a bounded latest-event projection, preserving `unknown` call/reset semantics and fixture/live separation. Its first executable comparison should read an idle disposable source's pre-call snapshot, deliver exactly one nonce instruction through the existing queued-message command after explicit safe launch binding, and read its response plus post-call snapshot/events. Correlate the nonce, session IDs, ordering, context gauge and compaction state; if per-call usage remains absent, isolate that exact semantic dependency for source/maintainer clarification. A send receipt alone must not pass consumption or occupancy gates.

Before implementing automatic transitions, compare the newer G54/G55 mechanisms with this branch's exact-target/manual adapter and approved Q3A. Reuse host-neutral invariants and queue transport where verified; do not merge main wholesale, copy same-wrapper identity into a distinct-wrapper successor, send `/clear` to CodeLayer speculatively, or change the approved product decision. The existing `capabilities` operation still returns static unavailable observation/transition groups; that is an implementation limitation, not a discovery proving the host lacks them.

### Executed Checks And Evidence Retention

Nine bounded API read attempts: seven succeeded, two were rejected for input shape and corrected. Each private read wrapper imposed a 25-second subprocess timeout and a 4 MiB per-output-file `RLIMIT_FSIZE`; raw responses/errors are under `/tmp/handoff-capability-recheck.bflezU/`, a private temporary directory. None hit those limits. Retained raw responses include other session content, so they are not copied into shared artifacts. The projections and references in this document are the durable redacted record. Temporary files are not a permanent archive.

Ran from the main source checkout, with bytecode writes disabled and fake HumanLayer/isolated HOME/state fixtures:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest -q tests.test_launch.HumanLayerTriggerTests.test_save_queues_only_the_clear tests.test_launch.HumanLayerTriggerTests.test_retried_save_never_queues_a_second_clear tests.test_launch.HumanLayerTriggerTests.test_automatic_mode_off_queues_nothing tests.test_launch.TurnStarterTests.test_session_start_after_the_queued_clear_queues_one_turn_starter tests.test_launch.TurnStarterTests.test_second_session_start_or_rerun_never_queues_twice tests.test_launch.TurnStarterTests.test_failing_cli_at_session_start_still_injects_the_launch
```

Result: **6 tests passed in 3.135s**. This verifies existing Claude bridge mechanics against fakes, not live CodeLayer behavior. The current branch's implementation suites were not rerun for this documentation-only investigation. No source checkout/installed skill changes, host mutations, session launches, hook/trust/permission changes, commits or pushes occurred. The pre-existing `.gitignore` edit is preserved. Phase 2's controlled one-call/one-event/one-instruction acceptance remains unchecked.

## Earlier Phase 2 Record

The following sections retain the original assessment and test history. Their broad dependency conclusions are narrowed by the concrete recheck above; they must not be read as proof of absent product capabilities.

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
