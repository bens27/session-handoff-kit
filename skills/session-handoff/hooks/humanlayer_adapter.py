"""Manual HumanLayer continuation and read-only capability assessment; no session launch."""
import argparse
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

import handoff_identity as identity
import handoff_protocol as protocol
from handoff_contract import exit_status
from handoff_record import Record


class Refusal(ValueError):
    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


HOST_TIMEOUT = 20
HOST_RESPONSE_BYTES = 1_000_000
EVENT_LIMIT = 6


def host_rows(arguments, row_limit):
    process = None
    complete = False
    try:
        deadline = time.monotonic() + HOST_TIMEOUT
        process = subprocess.Popen(['humanlayer', 'api', 'sync', *arguments],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        raw = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise ValueError('Host query timed out.')
                chunk = os.read(process.stdout.fileno(), min(65536, HOST_RESPONSE_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
                if len(raw) > HOST_RESPONSE_BYTES:
                    raise ValueError('Host response exceeded its bound.')
        code = process.wait(timeout=max(0, deadline - time.monotonic()))
        complete = True
        data = json.loads(raw)
        rows = data['rows']
        if (code or not isinstance(rows, list) or len(rows) > row_limit
                or not all(isinstance(row, dict) for row in rows)):
            raise ValueError('Malformed or excessive host rows.')
        return rows
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        raise Refusal('host-evidence-unavailable', 'A bounded authenticated HumanLayer query failed; no retry, launch or send was attempted.') from None
    finally:
        if process is not None:
            if not complete:
                try:
                    if os.name == 'posix':
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass
                process.wait()
            process.stdout.close()


def host_row(kind, identifier):
    where = dict(type='comparison', field=['id'], operator='eq', value=identifier)
    rows = host_rows([kind, '--where', json.dumps(where), '--limit', '2'], 2)
    matches = [r for r in rows if r.get('id') == identifier]
    if len(matches) != 1:
        raise Refusal('host-evidence-unavailable', 'Host identity is missing or ambiguous.')
    return matches[0]


def canonical_directory(value):
    if not isinstance(value, str) or not value or not (value.startswith('/') or value.startswith('~/')):
        raise Refusal('worktree-mismatch', 'The host did not report an absolute accessible working directory.')
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise Refusal('worktree-mismatch', 'The host working directory is not accessible here.')
    return str(path)


def _observe(root, task_id):
    session = os.environ.get('HUMANLAYER_SESSION_ID', '').strip()
    if not session or session.startswith('synthetic-'):
        raise Refusal('identity-unavailable', 'No current HumanLayer session in the host environment; never copy an ID from prose or invent a native Codex identity.')
    try:
        expires = float(os.environ['HUMANLAYER_SESSION_EXPIRES'])
        host = json.loads(os.environ['RIPTIDE_DAEMON_EXPECTED_IDENTITY'])['hostId']
        if not time.time() < expires or not isinstance(host, str) or not host:
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise Refusal('identity-unavailable', 'Current HumanLayer environment provenance is missing, malformed or expired.') from None
    row = host_row('sessions', session)
    if (row.get('task_id') != task_id or row.get('host_id') != host
            or row.get('coding_agent') != 'codelayer' or row.get('provider') != 'codex'
            or row.get('status') != 'running'):
        raise Refusal('identity-conflict', 'Current session metadata disagrees with the requested task, local host or running CodeLayer/Codex runtime.')
    actual = canonical_directory(row.get('working_directory'))
    if actual != os.path.realpath(root) or identity.project_root(actual) != actual:
        raise Refusal('worktree-mismatch', 'Run from the exact canonical host worktree; do not bind a parent project or another checkout.')
    task = host_row('tasks', task_id)
    workspace = task.get('workspace_id')
    if 'workspace_id' not in task or (workspace is not None and (not isinstance(workspace, str) or not workspace)):
        raise Refusal('identity-conflict', 'Task workspace metadata is missing or malformed; only explicit null means no workspace.')
    if row.get('workspace_id') is not None and row['workspace_id'] != workspace:
        raise Refusal('identity-conflict', 'Session and task workspace metadata conflict.')
    observed = dict(session_id=session, task_id=task_id, workspace_id=workspace, host_id=host,
                    root=actual, coding_agent='codelayer', provider='codex', observed_at=time.time(),
                    provenance='host environment plus authenticated humanlayer api sync sessions/tasks', manual_only=True)
    return observed, row


def observe(root, task_id):
    return _observe(root, task_id)[0]


def child_environment(observed):
    child = dict(os.environ)
    session = observed['session_id']
    for key in ('CODEX_THREAD_ID', 'HANDOFF_SESSION_ID'):
        if child.get(key) and child[key] != session:
            raise Refusal('identity-conflict', 'An inherited kit/native session identity conflicts with HumanLayer; do not overwrite it to bypass the conflict.')
    if child.get('CODEX_THREAD_ID'):
        raise Refusal('identity-conflict', 'Native Codex thread evidence is not a HumanLayer session binding.')
    child.update(HANDOFF_SESSION_ID=session, HANDOFF_TERMINAL_ID='humanlayer-' + session,
                 HANDOFF_PROCESS_ANCHOR='0', HANDOFF_AUTO='0', AUTORESUME='0',
                 CONTEXT_WATCH_AUTORESUME='0')
    return child


def snapshot_fields(row, observed):
    def count(value, minimum=0):
        return value if type(value) is int and value >= minimum else None

    context = dict(context_window_tokens=count(row.get('context_window_tokens')),
                   context_window_limit=count(row.get('context_window_limit'), 1),
                   is_compacting=row.get('is_compacting') if type(row.get('is_compacting')) is bool else None)
    context['unavailable_fields'] = [key for key, value in context.items() if value is None]
    context['available'] = not context['unavailable_fields']
    if (context['available'] and context['context_window_tokens'] > context['context_window_limit']):
        context['available'] = False
    settings = {}
    for key in ('coding_agent', 'provider', 'model', 'resolved_model', 'effort', 'permissions_mode'):
        value = row.get(key)
        settings[key] = value if isinstance(value, str) and value.strip() and len(value) <= 200 else None
    settings['fast_mode'] = row.get('fast_mode') if type(row.get('fast_mode')) is bool else None
    settings['unavailable_fields'] = [key for key, value in settings.items() if value is None]
    return dict(outcome='partial', observed_at=time.time(), identity=observed, context=context,
                settings=settings, events=dict(available=False, rows=[], refusal=None),
                semantics=dict(last_call_proven=False, reset_order_proven=False,
                               instruction_consumption_proven=False),
                provenance='authenticated host snapshots, not completed-call or live-trace proof')


def collect_snapshots(row, observed):
    result = snapshot_fields(row, observed)
    sort = dict(field=['created_at'], direction='desc', nulls='last')
    try:
        rows = host_rows(['conversation-events', '--session-id', observed['session_id'],
                          '--limit', str(EVENT_LIMIT), '--sorts', json.dumps(sort)], EVENT_LIMIT)
        projected = []
        seen = set()
        text_fields = ('id', 'coding_agent_event_id', 'session_id', 'task_id', 'event_type', 'role',
                       'tool_call_id', 'tool_name', 'parent_tool_use_id', 'tool_result_for_id')
        for event in rows:
            if (event.get('session_id') != observed['session_id'] or event.get('task_id') != observed['task_id']
                    or not isinstance(event.get('id'), str) or not 0 < len(event['id']) <= 200
                    or event['id'] in seen):
                raise Refusal('event-binding-mismatch', 'Event identity is missing, duplicated or belongs to another session/task; no rows retained.')
            seen.add(event['id'])
            item = {key: value if isinstance(value := event.get(key), str) and len(value) <= 200 else None
                    for key in text_fields}
            for key in ('input_tokens', 'output_tokens', 'run_index'):
                value = event.get(key)
                item[key] = value if type(value) is int and value >= 0 else None
            for key in ('created_at', 'updated_at'):
                value = event.get(key)
                item[key] = value if ((type(value) is int and value >= 0)
                                      or (isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 20)) else None
            projected.append(item)
        result['events'] = dict(available=True, rows=projected, refusal=None)
        result['outcome'] = 'collected'
    except Refusal as exc:
        result['events']['refusal'] = dict(reason=exc.reason, detail=str(exc))
    return result


def capabilities(root, task_id, *, collect=False, expected=None):
    """Assess only implemented, documented seams; metadata cannot certify automation."""
    observed = None
    manual_refusals = []
    try:
        observed, row = _observe(root, task_id)
        child_environment(observed)
    except Refusal as exc:
        manual_refusals.append(dict(reason=exc.reason, detail=str(exc)[:500]))
    snapshots = dict(outcome='not-requested')
    if collect:
        if not expected or set(expected) != {'session_id', 'workspace_id', 'host_id'}:
            raise Refusal('snapshot-binding-required', 'Snapshot collection requires explicit session, workspace (or null), and host IDs.')
        if manual_refusals:
            snapshots = dict(outcome='unavailable', refusals=manual_refusals)
        else:
            if any(observed[key] != expected[key] for key in expected):
                raise Refusal('snapshot-binding-mismatch', 'Requested snapshot binding disagrees with current host identity; no events read.')
            snapshots = collect_snapshots(row, observed)
    observation_refusals = [
        dict(reason='last-call-usage-unavailable', detail='Context gauges and event token fields are snapshots, not verified last-call occupancy; completed-call binding, formula and model/window provenance remain unproven.'),
        dict(reason='reset-semantics-unavailable', detail='Need documented compaction/reset boundaries and ordering/replay behavior for the same usage feed.'),
        dict(reason='lifecycle-delivery-unavailable', detail='Need a supported ordered completed-call notification and correlated same-session instruction delivery receipt; continue/send help alone does not prove delivery.')]
    transition_refusals = [
        dict(reason='continuation-scope-unavailable', detail='Need independently observed source/successor identity and a concurrent-session-safe continuation scope; task ID and inherited terminal variables are insufficient.'),
        dict(reason='effective-settings-unavailable', detail='Observed launch fields are not proof of complete effective settings or their preservation across a successor launch.'),
        dict(reason='source-quiescence-unavailable', detail='Need a source-quiescence guarantee before successor execution and complete settled worker/process inventory.'),
        dict(reason='launch-reconciliation-unavailable', detail='Need documented durable request correlation, idempotency and status reconciliation after uncertain acceptance; create --session-id alone does not establish those guarantees.'),
        dict(reason='fresh-start-unavailable', detail='Need supported evidence that minimal-prompt creation excludes prior conversation and independently binds exact checkpoint adoption.')]
    def operation(refusals):
        return dict(available=not refusals, refusals=list(refusals))
    return dict(
        format=1, outcome='assessed', manual_only=True, automatic_enabled=False,
        evidence_level='metadata-assessment-not-live-capability-proof',
        manual=dict(available=not manual_refusals, identity=observed, refusals=manual_refusals),
        snapshots=snapshots,
        observation=dict(available=False, occupancy_tokens=None, refusals=observation_refusals),
        automatic_transition=dict(available=False, refusals=transition_refusals),
        operations=dict(save=operation(manual_refusals), retrieve=operation(manual_refusals),
                        manual_resume=operation(manual_refusals),
                        pressure_notice=operation(manual_refusals + observation_refusals),
                        automatic_transition=operation(manual_refusals + observation_refusals + transition_refusals)),
        evidence=[dict(interface='humanlayer api sync sessions/tasks', scope='Fresh exact-ID metadata queries only; environment cross-check is the manual seam, not automatic attestation.'),
                  dict(interface='humanlayer api sync conversation-events', scope='Optional bounded latest-event projection only; no completed-call/reset/consumption proof.'),
                  dict(interface='humanlayer api sessions v2 continue/create --help', scope='Delivery/creation interfaces exist; not invoked, no automatic contract established.')],
        bounds=dict(max_metadata_queries=2, rows_per_query=2, max_event_queries=int(collect),
                    event_rows_per_query=EVENT_LIMIT, timeout_seconds_per_query=HOST_TIMEOUT,
                    response_read_bytes_per_query=HOST_RESPONSE_BYTES, launches=0, instruction_sends=0),
        action='Use on-request manual saving/continuation. Optional snapshots are evidence for a controlled disposable-task trace, never automatic capability or last-call proof.')


def ledger_call(args, root, env, request=None):
    done = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('handoff_ledger.py')), *args],
                          cwd=root, env=env, input=json.dumps(request) if request is not None else None,
                          text=True, capture_output=True, timeout=120)
    try:
        out = json.loads(done.stdout)
        if not isinstance(out, dict):
            raise ValueError()
        return out
    except ValueError:
        raise Refusal('protocol-unavailable', 'The existing protocol did not return JSON; preserve draft/checkpoint and inspect the installation.') from None


def dispatch(request, root, task_id):
    observed = observe(root, task_id)
    env = child_environment(observed)
    if not isinstance(request, dict):
        raise Refusal('invalid-request', 'Supply a dispatch JSON object.')
    request = dict(request)
    if request.get('session') not in (None, observed['session_id']):
        raise Refusal('identity-conflict', 'Request session differs from the independently observed current session.')
    if request.get('operation') not in ('save', 'retrieve', 'resume') or any(k in request for k in ('host', 'override')):
        raise Refusal('manual-only', 'Only explicit on-request save, retrieve and resume are supported; no automatic adoption or host restart.')
    request['session'] = observed['session_id']
    if request['operation'] == 'resume':
        target = request.get('target')
        if not isinstance(target, str) or not target.endswith('.md') or request.get('authorization') != {'source': 'user'}:
            raise Refusal('authorization-required', 'Manual continuation needs the user-selected exact checkpoint path and current user authorization.')
        target = os.path.realpath(os.path.join(observed['root'], target))
        checkpoint = Record.load(target)
        if not checkpoint.trusted() or checkpoint.get('project') != observed['root']:
            raise Refusal('checkpoint-untrusted', 'The exact checkpoint must be an authenticated publication for this canonical worktree.')
        source_id = checkpoint.get('session_id')
        if source_id == observed['session_id']:
            raise Refusal('successor-identity-mismatch', 'Stop source work and open one fresh same-task/worktree CodeLayer/Codex session before continuing.')
        source = host_row('sessions', source_id)
        if (source.get('task_id') != task_id or source.get('host_id') != observed['host_id']
                or source.get('coding_agent') != 'codelayer' or source.get('provider') != 'codex'
                or (source.get('workspace_id') is not None and source['workspace_id'] != observed['workspace_id'])
                or canonical_directory(source.get('working_directory')) != observed['root']):
            raise Refusal('source-binding-mismatch', 'The publication source belongs to another task, host or worktree.')
        request['target'] = target
    out = ledger_call(['dispatch', '--root', observed['root'], '--input', '-'], observed['root'], env, request)
    if (request['operation'] == 'resume' and out.get('code') == 'ok'
            and out.get('authorized_to_execute') is True):
        # Re-dispatch above applies holds, foreign-owner and pending-intent gates.
        out = ledger_call(['resume', request['target'], '--root', observed['root'],
                           '--session', observed['session_id'], '--exact'], observed['root'], env)
    elif request['operation'] == 'retrieve' and out.get('code') == 'ok':
        out = ledger_call(['prepare', out['target']['path'], '--root', observed['root'],
                           '--session', observed['session_id'], '--exact'], observed['root'], env)
    if out.get('code') == 'saved' and out.get('transition', {}).get('kind') == 'new-session':
        out['transition'] = dict(kind='new-session', action='Saved only. Stop source work; manually open one fresh CodeLayer/Codex session on this task and worktree. No transcript handoff.')
        out['resume_prompt'] = 'Use the session-handoff HumanLayer manual adapter to resume exactly ' + json.dumps(out['path']) + ' on task ' + task_id + '; this is my authorization to continue.'
        out['next_action'] = dict(kind='continue', command='', text=out['transition']['action'] + ' ' + out['resume_prompt'])
    elif out.get('next_action', {}).get('kind') == 'run':
        # Never emit an unbound command that loses the operation-scoped environment.
        out['next_action']['command'] = ''
        out['next_action']['kind'] = 'ask'
        out['next_action']['text'] = 'Use this adapter again with the completed save draft, or an authorized exact resume request; do not run an unbound native command.'
    out['humanlayer'] = observed
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['dispatch', 'capabilities'])
    parser.add_argument('--root', default='.')
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--input', default='-')
    parser.add_argument('--collect-snapshots', action='store_true', help='Opt in to bounded context/settings and latest-event snapshots; never proves last-call semantics')
    for name in ('session-id', 'workspace-id', 'host-id'):
        parser.add_argument('--' + name)
    args = parser.parse_args()
    try:
        if args.operation == 'capabilities':
            expected = dict(session_id=args.session_id,
                            workspace_id=None if args.workspace_id == 'null' else args.workspace_id,
                            host_id=args.host_id) if all((args.session_id, args.workspace_id, args.host_id)) else None
            out = capabilities(args.root, args.task_id, collect=args.collect_snapshots, expected=expected)
        else:
            if args.collect_snapshots:
                raise Refusal('invalid-request', 'Snapshot collection is a separate capabilities operation, never dispatch.')
            out = dispatch(json.loads(protocol.read_cli_input(args.input)), args.root, args.task_id)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        out = dict(outcome='blocked', reason=getattr(exc, 'reason', 'invalid-request'),
                   action=str(exc)[:500], manual_only=True)
    print(json.dumps(out))
    if out['outcome'] == 'assessed':
        return 0
    return exit_status('dispatch' if 'code' in out else 'protocol', out['outcome'])


if __name__ == '__main__':
    sys.exit(main())
