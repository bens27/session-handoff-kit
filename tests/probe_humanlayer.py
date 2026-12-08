#!/usr/bin/env python3
"""Explicit disposable-task receipt/capability probes. Never creates or transitions sessions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/session-handoff/hooks'))
import humanlayer_adapter as adapter
import handoff_ledger as ledger
import handoff_protocol as protocol
from handoff_record import Record


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def local_file(root, name):
    path = (Path(root) / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Probe files must stay inside the disposable worktree.')
    return str(path)


def run(args):
    observed = adapter.observe(args.root, args.task_id)
    level = 'fixture-only' if args.fixture_only else 'live-receipts-ui-review-pending'
    if not args.fixture_only and not (args.live and args.disposable_task):
        raise ValueError('Live checks require --live --disposable-task; at most two sessions, one manually opened successor, no automatic launch.')
    record = Path(args.record).resolve()
    if args.stage == 'start':
        if record.exists():
            raise ValueError('Record already exists; preserve it. A probe never resets its session bound.')
        if not all((args.protected, args.expected_output, args.expected_text, args.limits)):
            raise ValueError('Start needs --protected, --expected-output, --expected-text and --limits (record host-supported cost/time limits, or explicitly unavailable).')
        protected = local_file(observed['root'], args.protected)
        expected = local_file(observed['root'], args.expected_output)
        if expected == protected or Path(expected).exists():
            raise ValueError('Expected output must be distinct and absent before continuation.')
        source = adapter.host_row('sessions', observed['session_id'])
        state = dict(format=1, evidence_level=level, source=observed, protected=protected,
                     protected_sha256=file_hash(protected), expected_output=expected,
                     expected_text=args.expected_text, limits=args.limits,
                     launch_settings={k: source.get(k) for k in ('model', 'effort', 'permissions_mode', 'fast_mode')})
        state['seal'] = ledger.seal('humanlayer-manual-probe', digest(state))
        protocol.write_json(str(record), state)
        return dict(outcome='started', evidence_level=level, record=str(record),
                    action='Save a checkpoint now; stop source work. Manually open one fresh same-task/worktree CodeLayer/Codex session with only the exact continuation request. Keep launch/UI evidence separately.')
    state = protocol.load_state_json(str(record))
    seal = state.pop('seal', None)
    if not ledger.valid_seal(seal, 'humanlayer-manual-probe', digest(state)):
        raise ValueError('Probe start record is unauthenticated or modified.')
    if state['evidence_level'] != level:
        raise ValueError('Fixture evidence cannot be upgraded to live evidence.')
    source = state['source']
    if source['session_id'] == observed['session_id']:
        raise ValueError('A distinct manually opened successor is required.')
    for field in ('root', 'task_id', 'workspace_id', 'host_id'):
        if source[field] != observed[field]:
            raise ValueError('Successor differs at ' + field)
    if not args.checkpoint:
        raise ValueError('Check needs --checkpoint with the exact saved path.')
    path = os.path.realpath(args.checkpoint)
    checkpoint = Record.load(path)
    receipt = protocol.read_receipt(observed['root'], observed['session_id'], path)
    checks = dict(
        authenticated_publication=checkpoint.trusted(),
        exact_checkpoint=ledger.resolve(path, observed['root'])['authoritative'] == path,
        source_matches=checkpoint.get('session_id') == source['session_id'],
        distinct_successor=source['session_id'] != observed['session_id'],
        preparation=protocol.valid_transfer_receipt(observed['root'], observed['session_id'], path, receipt)
                    and receipt.get('path') == path and receipt.get('fingerprint') == protocol.snapshot(path),
        verified=receipt.get('verified') is True,
        acknowledged=checkpoint.get('status') == 'resumed' and checkpoint.get('resumed_by') == observed['session_id']
                     and receipt.get('acknowledged_at') == checkpoint.get('resumed'),
        continuation_output=Path(state['expected_output']).read_text() == state['expected_text'],
        protected_unchanged=file_hash(state['protected']) == state['protected_sha256'])
    result_path = str(record) + '.result.json'
    if os.path.exists(result_path):
        previous = protocol.load_state_json(result_path)
        if previous.get('successor', {}).get('session_id') != observed['session_id']:
            raise ValueError('The one-successor bound is exhausted; preserve this record.')
    result = dict(outcome='checked' if all(checks.values()) else 'failed', checks=checks,
                  evidence_level=level, source=source, successor=observed, checkpoint=path,
                  launch_settings=state['launch_settings'], limits=state['limits'],
                  manual_checks=['Review launch evidence: no old conversation inherited.',
                                 'Review saved versus resumed status in the HumanLayer UI.'])
    protocol.write_json(result_path, result)
    return result


def run_capabilities(args):
    if not args.fixture_only and not (args.live and args.disposable_task):
        raise ValueError('Capability checks require --live --disposable-task, or --fixture-only; no calls, instruction sends or session launches are authorized by this probe.')
    record = Path(args.record).absolute()
    if record.exists() or record.is_symlink():
        raise ValueError('Evidence output already exists; preserve it, never upgrade fixtures or retry collection implicitly.')
    expected = dict(session_id=args.session_id, workspace_id=None if args.workspace_id == 'null' else args.workspace_id,
                    host_id=args.host_id)
    report = adapter.capabilities(args.root, args.task_id, collect=True, expected=expected)
    observed = report['manual']['identity']
    if not report['manual']['available']:
        raise ValueError('Manual identity unavailable; inspect adapter capabilities before probing.')
    for field in ('session_id', 'workspace_id', 'host_id'):
        expected = getattr(args, field)
        if field == 'workspace_id' and expected == 'null':
            expected = None
        if observed[field] != expected:
            raise ValueError('Disposable-task binding differs at ' + field)
    snapshots = report['snapshots']
    result = dict(outcome='observed' if snapshots['outcome'] == 'collected' else 'partial', reason='call-contract-unproven',
                  evidence_level='fixture-only' if args.fixture_only else 'host-snapshots-not-live-contract-proof',
                  live_trace_proven=False, assessment=report, limits=args.limits[:500],
                  collected=dict(completed_calls=0, lifecycle_events=0, instructions=0,
                                 session_snapshots=1, conversation_events=len(snapshots['events']['rows'])),
                  action='Host snapshots only, not proven last-call occupancy, reset ordering or instruction consumption. Automatic operations remain unavailable; no launch or send attempted.')
    # Exclusive creation prevents replacing evidence, including through a final symlink.
    fd = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as output:
        json.dump(result, output)
        output.write('\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    manual = sub.add_parser('manual', description='Two-session maximum, one manual successor. No launch API, hooks, telemetry or automatic retries. Each host query has a 20-second/1MB bound; receipt evidence does not prove fresh conversation history.')
    manual.add_argument('--stage', choices=['start', 'check'], required=True)
    manual.add_argument('--root', required=True)
    manual.add_argument('--task-id', required=True)
    manual.add_argument('--record', required=True, help='Private source baseline; check writes RECORD.result.json')
    opt = manual.add_mutually_exclusive_group(required=True)
    opt.add_argument('--live', action='store_true')
    opt.add_argument('--fixture-only', action='store_true', help='Never labeled live, even with host-shaped fixtures')
    manual.add_argument('--disposable-task', action='store_true', help='Explicit confirmation that this task/worktree is disposable')
    for name in ('protected', 'expected-output', 'expected-text', 'limits', 'checkpoint'):
        manual.add_argument('--' + name)
    capabilities = sub.add_parser('capabilities', description='Read-only snapshots on an explicitly identified disposable task. Bounds: two exact-ID metadata queries (two rows each) and one latest-event query (six rows), 20 seconds and 1MB response bytes per query. Observed context/settings and projected events are not last-call occupancy or a proven lifecycle trace. Completed-call/lifecycle/instruction counts remain zero. Exit 0 means snapshots observed, 1 means partial or failed collection. No polling, hydration, sends, launches or retries. Fixture input cannot certify live provenance.')
    for name in ('root', 'task-id', 'session-id', 'workspace-id', 'host-id', 'record', 'limits'):
        capabilities.add_argument('--' + name, required=True,
                                  help='Use null for no workspace' if name == 'workspace-id' else None)
    capability_opt = capabilities.add_mutually_exclusive_group(required=True)
    capability_opt.add_argument('--live', action='store_true', help='Explicit read-only host opt-in, not proof of a live capability trace')
    capability_opt.add_argument('--fixture-only', action='store_true', help='Always labeled fixture-only; cannot be upgraded')
    capabilities.add_argument('--disposable-task', action='store_true', help='Required with --live; never use the implementation session')
    args = parser.parse_args()
    try:
        result = run_capabilities(args) if args.mode == 'capabilities' else run(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = dict(outcome='failed', action=str(exc)[:500] + ' Preserve checkpoint and evidence; never launch replacement sessions automatically.')
    print(json.dumps(result))
    return int(result['outcome'] in ('failed', 'blocked', 'partial'))


if __name__ == '__main__':
    sys.exit(main())
