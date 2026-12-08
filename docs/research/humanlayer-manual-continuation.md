# HumanLayer Manual Continuation Acceptance

Status: **live machine-checked save/continue proof passed on 2026-12-07; independent UI/history-fidelity review remains pending**. Two real disposable CodeLayer/Codex sessions were explicitly launched under current user authorization, not through an automatic replacement implementation. The earlier fixture results remain separate evidence.

## Executed Live Proof (2026-12-07)

Baseline: collector commit `66e76a4`. Supported task-create/session-launch help and actual implementation-session settings were inspected first. A new independent disposable Git working tree was initialized without commits, project setup, copied credentials or repository agent instructions. One workspace-less freeform task was created without a first session; an exact-ID read confirmed its null workspace and intended root, and a bounded task-session read confirmed zero sessions before source launch. Full identifiers and paths are retained in private task artifact `05-live-target-proof.md`, not reproduced in this redacted record.

- Exactly one source and one distinct successor were launched with fixed client-generated session/event IDs. Both API calls exited 0 and their exact identities were independently read back. No create was retried, no extra session was created, and no interrupt was needed.
- Settings matched on both actual session rows: `coding_agent=codelayer`, `provider=codex`, `model=gpt-6.1-sol`, `effort=medium`, `fast_mode=false`, `permissions_mode=bypass`. This preserved the observed source configuration under the user's authorization, without broadening it. `resolved_model` and native session IDs stayed null; no values were inferred.
- CLI version: 0.40.0. The selected sole online host reported daemon `riptide-v0.203.1`. Task/session launch exposes no hard model cost, token, turn or wall-clock cap. This absence was recorded, alongside the two-session/one-successor bound and a coordinator observation deadline of 240 seconds per session followed by one target-only interrupt if necessary. That operational mechanism is not a hard billing cap; actual billed cost was not established.
- The real source ran the prepared source procedure once, collected private pre/post snapshots, started the existing manual probe and published the supplied checkpoint through the checkout's public adapter CLI. Publication ID: `ee17b8c2506e7324702a803a027d77e9a198503128f7d8a8305302ae34428f74`. The source's protected bytes were unchanged and continuation output was absent before successor launch.
- Before successor launch, fresh metadata showed the source `ready_for_input` with matching settings. Its persisted events contained one `bash source.sh` tool call, its matching completed result and a later final saved receipt. The successor's creation timestamp was after that final source event. No subagents/background work were requested or started by the fixed source procedure. This establishes observed quiescence, not process termination or a general host quiescence API.
- The successor received only an exact checkpoint-adoption request plus kit/receipt-check pointers, not the source conversation or continuation nonce. The exact client-generated initial event was queried independently; its content exactly matched the sent prompt and contained no nonce. The successor performed exact authorized resume, received the checkpoint body, produced its specified output and ran the existing live manual probe.
- `manual.json.result.json` reported `outcome: checked`, `evidence_level: live-receipts-ui-review-pending`, with **all nine checks true**: authenticated publication, exact checkpoint, matching source, distinct successor, preparation, recorded verification, acknowledgement, expected continuation output and unchanged protected hash. Original result SHA256: `3af897d5a7982003441a19a84c0c761c083c2e56ffc32c066e1510975fcda17f`.
- A separate coordinator verifier reloaded the authenticated checkpoint, protected bytes and output, compared both actual session settings, checked the exact initial event and source ordering, and confirmed exactly two sessions, both idle. Its private output is `verified-live-summary.json`; the redacted durable task artifact is `06-live-receipt-summary.json`. These are observations of real host sessions, not fake-CLI fixture records.

The private bundle is under the run's mode-0700 temporary parent, with mode-0600 receipt/snapshot/API evidence files. Preserve it for review; it is temporary local evidence, not a portable public archive. The exact checkpoint was published in the kit's normal user handoff store, not copied into this repository. The implementation session was never used as the source or transitioned. No global hook/config/trust/permission change, product runtime change, commit or push occurred; the pre-existing `.gitignore` edit was preserved.

### What Remains Unproven

The sent payload and persisted initial message prove this experiment did not explicitly transfer the source transcript. Distinct wrapper IDs, null lineage fields and successful exact resume do not independently prove the absence of all hidden host context. HumanLayer UI/history-fidelity review remains pending. This controlled user-authorized pair is not proof of automatic launch idempotency, quiescence, crash reconciliation, pressure instruction delivery or lifecycle reset/order semantics.

### Post-Experiment Validation

- Existing adapter/probe fixture regressions were rerun separately: `/tmp/handoff-phase1-venv/bin/python -m pytest -q tests/test_humanlayer_adapter.py`: **23 passed, 29 subtests passed in 29.85s**. These are not included in the live-check count.
- The durable redacted JSON summary was machine-compared with the original live checks, receipt SHA256 and two-session bound. `git diff --check` passed. This advance changes only evidence documents and task artifacts; no runtime/probe behavior changed, so no new behavior red/green cycle or package rebuild was necessary.

## Available Evidence

- Read directly: installed HumanLayer launch-session reference and CLI help for read-only `api sync sessions`/`tasks`. Bounded authenticated queries matched the host-injected implementation session with a running CodeLayer/Codex row and intended host/root. The task independently supplied workspace identity; the session row omitted it.
- Deterministic tests use isolated HOME/state and a fake authenticated-API-shaped CLI. Exact-resume regressions execute the real local protocol. These prove local behavior, not host fresh-context semantics.
- Read directly: comms report `msg_qpvs4ilwtg5ruvuk23tnfelrsy`. Its first filesystem read of `LAUNCH.md` returned ENOENT in another project's Claude-to-Codex continuation; the agent recovered from supplied conversation and `coordination.md`. The reporter explicitly did not establish a ledger-dispatch defect. No matching kit source reference was found before adding this report to documentation; no unrelated host/native-handoff fix is included.

## Acceptance Checklist

The live pair above follows the existing manual adapter/probe journey with one source and one explicitly created successor under current user authorization, at most two sessions total. It does not add an automatic launch path to the kit.

- [x] Authenticated save in the disposable source.
- [x] Source observed quiescent; exactly one same-task/worktree CodeLayer/Codex successor explicitly created under user authorization.
- [x] Exact preparation, recorded verification and acknowledgement checked by the live probe.
- [x] Expected output and protected-file hash checked by the live probe.
- [x] Explicit launch payload and persisted initial event reviewed: exact match, no source transcript or continuation nonce in the request.
- [ ] Launch evidence reviewed: successor did not inherit old conversation.
- [ ] HumanLayer UI reviewed: saved and resumed are understandable and distinct.

Until these checks pass, the manual milestone is not complete. Automatic pressure protection and automatic replacement are outside Phase 1.
