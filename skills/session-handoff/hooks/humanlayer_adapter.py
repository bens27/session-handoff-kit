"""Manual HumanLayer continuation and read-only capability assessment; no session launch."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import handoff_identity as identity
import handoff_protocol as protocol
from handoff_contract import exit_status
from handoff_record import Record


class Refusal(ValueError):
    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


def host_row(kind, identifier):
    where = dict(type='comparison', field=['id'], operator='eq', value=identifier)
    with tempfile.TemporaryFile() as output:
        try:
            done = subprocess.run(['humanlayer', 'api', 'sync', kind, '--where', json.dumps(where),
                                   '--limit', '2'], stdout=output, stderr=subprocess.DEVNULL, timeout=20)
            output.seek(0)
            raw = output.read(1_000_001)
            if done.returncode or len(raw) > 1_000_000:
                raise ValueError('Host query failed or exceeded its response bound.')
            data = json.loads(raw)
            rows = data['rows']
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise ValueError('Malformed host rows.')
            matches = [r for r in rows if r.get('id') == identifier]
            if len(matches) != 1:
                raise ValueError('Host identity is missing or ambiguous.')
            return matches[0]
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            raise Refusal('host-evidence-unavailable', 'A bounded authenticated HumanLayer metadata query failed; preserve the checkpoint and restore host access.') from None


def canonical_directory(value):
    if not isinstance(value, str) or not value or not (value.startswith('/') or value.startswith('~/')):
        raise Refusal('worktree-mismatch', 'The host did not report an absolute accessible working directory.')
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise Refusal('worktree-mismatch', 'The host working directory is not accessible here.')
    return str(path)


def observe(root, task_id):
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
    if workspace is not None and (not isinstance(workspace, str) or not workspace):
        raise Refusal('identity-conflict', 'Task workspace metadata is malformed.')
    if row.get('workspace_id') is not None and row['workspace_id'] != workspace:
        raise Refusal('identity-conflict', 'Session and task workspace metadata conflict.')
    return dict(session_id=session, task_id=task_id, workspace_id=workspace, host_id=host,
                root=actual, coding_agent='codelayer', provider='codex', observed_at=time.time(),
                provenance='host environment plus authenticated humanlayer api sync sessions/tasks', manual_only=True)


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


def capabilities(root, task_id):
    """Assess only implemented, documented seams; metadata cannot certify automation."""
    observed = None
    manual_refusals = []
    try:
        observed = observe(root, task_id)
        child_environment(observed)
    except Refusal as exc:
        manual_refusals.append(dict(reason=exc.reason, detail=str(exc)[:500]))
    observation_refusals = [
        dict(reason='last-call-usage-unavailable', detail='Need a supported session/call ID, order, last-call input/output occupancy and model/window provenance; event-list help does not define these semantics.'),
        dict(reason='reset-semantics-unavailable', detail='Need documented compaction/reset boundaries and ordering/replay behavior for the same usage feed.'),
        dict(reason='lifecycle-delivery-unavailable', detail='Need a supported ordered completed-call notification and correlated same-session instruction delivery receipt; continue/send help alone does not prove delivery.')]
    transition_refusals = [
        dict(reason='continuation-scope-unavailable', detail='Need independently observed source/successor identity and a concurrent-session-safe continuation scope; task ID and inherited terminal variables are insufficient.'),
        dict(reason='effective-settings-unavailable', detail='Need complete effective launch settings, not defaults or possibly omitted session-row fields.'),
        dict(reason='source-quiescence-unavailable', detail='Need a source-quiescence guarantee before successor execution and complete settled worker/process inventory.'),
        dict(reason='launch-reconciliation-unavailable', detail='Need documented durable request correlation, idempotency and status reconciliation after uncertain acceptance; create --session-id alone does not establish those guarantees.'),
        dict(reason='fresh-start-unavailable', detail='Need supported evidence that minimal-prompt creation excludes prior conversation and independently binds exact checkpoint adoption.')]
    def operation(refusals):
        return dict(available=not refusals, refusals=list(refusals))
    return dict(
        format=1, outcome='assessed', manual_only=True, automatic_enabled=False,
        evidence_level='metadata-assessment-not-live-capability-proof',
        manual=dict(available=not manual_refusals, identity=observed, refusals=manual_refusals),
        observation=dict(available=False, occupancy_tokens=None, refusals=observation_refusals),
        automatic_transition=dict(available=False, refusals=transition_refusals),
        operations=dict(save=operation(manual_refusals), retrieve=operation(manual_refusals),
                        manual_resume=operation(manual_refusals),
                        pressure_notice=operation(manual_refusals + observation_refusals),
                        automatic_transition=operation(manual_refusals + observation_refusals + transition_refusals)),
        evidence=[dict(interface='humanlayer api sync sessions/tasks', scope='Fresh exact-ID metadata queries only; environment cross-check is the manual seam, not automatic attestation.'),
                  dict(interface='humanlayer api sessions events list / sync conversation-events --help', scope='Read interfaces exist; no verified usage or lifecycle schema.'),
                  dict(interface='humanlayer api sessions v2 continue/create --help', scope='Delivery/creation interfaces exist; not invoked, no automatic contract established.')],
        bounds=dict(max_metadata_queries=2, rows_per_query=2, timeout_seconds_per_query=20,
                    response_read_bytes_per_query=1_000_000, launches=0, instruction_sends=0),
        action='Use on-request manual saving/continuation. Automatic support requires the upstream contracts in refusals and a bounded disposable-task trace; this report never enables it.')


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
    args = parser.parse_args()
    try:
        if args.operation == 'capabilities':
            out = capabilities(args.root, args.task_id)
        else:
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
