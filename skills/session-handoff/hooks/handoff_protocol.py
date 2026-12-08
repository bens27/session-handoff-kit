"""Public handoff workflow with advisory size targets. Stdlib only; legacy ledger is the file adapter."""

import argparse
import errno
import json
import os
import re
import shlex
import sys
import hashlib
import tempfile
import time
from datetime import datetime

from handoff_contract import (command_template, continuation_command, ledger_command,
                              exit_status, emit_output, render_output, project_output,
                              continuity_items, continuation_document)
from handoff_contract import METADATA_FORMATS, checkpoint_metadata, metadata_problem, protocol_failure
import handoff_identity
import handoff_ledger as ledger
from handoff_review import read_review
import handoff_notes
import handoff_runs
import handoff_workspace as workspace
from handoff_record import Record, _read_receipt
from handoff_identity import default_session, terminal_id, terminal_session, truthy as _truthy  # noqa: F401

# A native CLI can parse a bare "resume" positional as its own subcommand.
AGENTSROOM_RESTART_PROMPT = 'continue the handoff'


def decode_state_json(raw):
    """Shared state is an object; malformed/deep JSON is recoverable corruption."""
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError('Malformed or excessively nested handoff state JSON.') from None
    if not isinstance(value, dict):
        raise ValueError('Handoff state must be a JSON object.')
    return value


def read_cli_input(path='-'):
    """Read strict UTF-8 from a CLI input file, or stdin for the conventional dash."""
    if path == '-':
        return sys.stdin.buffer.read().decode('utf-8')
    with open(path, encoding='utf-8') as stream:
        return stream.read()


def load_state_json(path, limit=None):
    with open(path, encoding='utf-8') as stream:
        return decode_state_json(stream.read() if limit is None else stream.read(limit))


def hooks_dir():
    """The one hooks directory every emitted command names: the installed
    ~/.agents/skills path when it resolves to these hooks, else their real path
    (same rule as context_watch.canonical_ledger)."""
    here = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    installed = os.path.join(os.path.expanduser('~'), '.agents', 'skills', 'session-handoff', 'hooks')
    return installed if os.path.isdir(installed) and os.path.realpath(installed) == here else here


def session_info(root):
    """Read live hook facts without scanning transcripts or changing identity."""
    recorded = terminal_session(root)
    session = default_session(root)
    note = ledger.read_session_note(root, session=session)
    return dict(outcome='recorded' if recorded else 'unrecorded',
                project=handoff_identity.project_root(root), terminal=terminal_id(),
                session_id=session, identity_source='hook' if recorded else ('host' if handoff_identity.host_session() else ('environment' if session else 'none')),
                host_session_id=handoff_identity.host_session(),
                transcript_path=note.get('transcript_path') or '',
                pressure_fired=bool(note.get('fired')),
                action=('Use the recorded session; omit --session for save/resume.' if recorded else
                        'Use the current host session; omit --session for save/resume.' if handoff_identity.host_session() else
                        'No hook-recorded identity. Use --session with this session\'s actual id; '
                        'generate one UUID only if the host supplies none. Transcript location is unavailable unless recorded by a hook.'))


NO_SESSION = dict(outcome='blocked', action='No session identity found: pass --session <this session id> (or set HANDOFF_SESSION_ID) and rerun. Never borrow another session identity.')


def paused_reasons(value, limit=120):
    """Guard-reason tokens only: front matter is file content and never reaches the model raw."""
    tokens = [t for t in ledger._split_csv(str(value)) if re.fullmatch(r'[a-z0-9-]+', t)]
    text = ', '.join(tokens)
    return text if len(text) <= limit else text[:limit].rsplit(',', 1)[0]


def hook_opening_note(event):
    """Read-only selection for the bounded hook worker; never adopt foreign work."""
    root = handoff_identity.project_root(event.get('cwd') or os.getcwd())
    session = str(event.get('session_id') or '')
    terminal = terminal_id()
    errors = []
    records = ledger._records(root, errors)
    if errors:
        return ''
    def owned(record):
        fm = record['fm']
        if fm.get('terminal'):
            return bool(terminal) and fm['terminal'] == terminal
        return bool(session) and fm.get('session_id') == session
    own = [r for r in records if owned(r) and
           (r['record'].is_open or r['record'].status == 'unpublished'
            or pending_delivery(root, r['path'], r['fm'], session))]
    if event.get('hook_event_name') == 'SessionStart':
        # Ordinary open topics must not hide publication repair for this terminal.
        own = [r for r in own if r['record'].status == 'unpublished']
        own.sort(key=lambda r: r['mtime'], reverse=True)
        own = own[:1]
    if not own:
        return ''
    pointer = 'handoff-status: Owned handoff state needs selection or trust review; load the session-handoff skill and ask before executing untrusted verification.'
    if len(own) > 1 and all(r['record'].is_open for r in own):
        # 736cdaab: the same just-parked rule as lookup; the pick still passes every trust check below.
        # bd774633: over lookup's candidate set too (scan: newest per topic, unclaimed, <= 14 days).
        now = time.time()
        listed = {os.path.realpath(h['path']) for h in ledger.scan(root)}
        views = sorted((dict(created=r['fm'].get('created'), terminal=r['fm'].get('terminal'), record=r)
                        for r in own if os.path.realpath(r['path']) in listed),
                       key=lambda v: _saved_age(v, now))
        pick = just_parked(views, terminal, now)
        if pick:
            own = [pick['record']]
    if len(own) != 1:
        return '' if event.get('hook_event_name') == 'SessionStart' else pointer
    record = own[0]
    checkpoint, path = record['record'], record['path']
    if checkpoint.status == 'unpublished':
        recovery = publication_recovery(root, path)
        return 'handoff-status: ' + recovery['text']
    if event.get('hook_event_name') == 'SessionStart':
        return ''
    # resolve() follows a topic's newest successor, even when a path was supplied.
    # Only advertise the shortcut when that authoritative record is also owned.
    authoritative = ledger.resolve(path, root)['authoritative']
    if checkpoint.paused and not record['problems'] and checkpoint.trusted():
        # A host-injected restart prompt reads like a typed one, so paused state never gets the lean command
        return ('handoff-status: Owned handoff %s is paused (%s); load the session-handoff skill and ask the user '
                'before continuing it.' % (json.dumps(path), paused_reasons(checkpoint.paused) or 'guard'))
    if (record['problems'] or checkpoint.paused
            or ledger._claimed_recently(checkpoint.fm, datetime.now())
            or authoritative != path or not checkpoint.trusted()):
        return pointer
    command = continuation_command(hooks_dir(), 'resume', path, session, 'path,body')
    if not session:
        return pointer
    return ('The session-handoff skill does not need to load. Run %s; follow its outcome/action, '
            'then continue with ## Next steps in the returned body. Run it exactly as given, with no head, '
            'pipe or redirect: its output is the complete required package.' % command)


def publication_recovery(root, path):
    """Describe a concrete recovery without blessing changed or legacy content."""
    repairable = False
    fm = {}
    try:
        text = read_text(path)
        checkpoint = Record(path, text)
        fm = checkpoint.fm
        intent = load_state_json(recovery_path(root, path))
        key = hashlib.sha256((os.path.realpath(ledger.project_root(root)) + '\0' + os.path.realpath(path)).encode()).hexdigest()
        repairable = (checkpoint.open_strict and intent.get('path') == os.path.realpath(path)
                      and os.path.realpath(intent.get('root', '')) == os.path.realpath(ledger.project_root(root))
                      and ledger.valid_seal(intent.get('seal'), key, hashlib.sha256(text.encode()).hexdigest()))
    except (OSError, ValueError, TypeError):
        pass
    abandon = ledger_command(hooks_dir(), 'abandon', path)
    if not repairable and _modified_after_publication(path, fm):
        # e636738f: the save completed; only the content changed after its authenticated receipt.
        note = command_template(os.path.join(hooks_dir(), 'handoff_ledger.py'), ('note', path),
                                '--text <the added text>')
        text = ('Published checkpoint %s: checkpoint modified after publication. Its authenticated receipt '
                'matches this checkpoint_id but not the current content, so the save is complete and nothing '
                'needs a draft or retry. Copy the text added after publication aside, restore the original '
                'published content (editor, VCS or backup history) until resume accepts it, then record the '
                'added text with: %s. Resume afterwards. Only if the original content cannot be restored, '
                'ask the user before explicitly abandoning it with: %s. '
                'Keep the session; do not clear.' % (json.dumps(path), note, abandon))
        return dict(path=path, kind='modified', code='publication_modified', command=note, text=text)
    command = (ledger_command(hooks_dir(), 'repair', path, '--root', ledger.project_root(root))
               if repairable else abandon)
    text = ('Incomplete checkpoint %s. ' % json.dumps(path))
    if repairable:
        text += 'In the publishing terminal, complete the unchanged publication with: %s. ' % command
    else:
        original = command_template(
            os.path.join(hooks_dir(), 'handoff_ledger.py'), ('save', '--session', fm.get('session_id') or ''),
            '--request-id <original-request-id> --input <original-draft.json>')
        text += ('No authenticated intent matches the current checkpoint. Preserve it for inspection; '
                 'if available, retry the original save request: %s. '
                 'Otherwise ask the user before explicitly abandoning it with: %s. '
                 'Abandonment closes the record without trusting or inheriting its content. ' % (original, abandon))
    text += 'Keep the session; do not clear. An unchanged resume retry cannot repair publication.'
    return dict(path=path, kind='repair' if repairable else 'abandon', command=command, text=text)


def _modified_after_publication(path, fm):
    """An authenticated receipt for this checkpoint_id whose fingerprint no longer matches (e636738f)."""
    try:
        receipt = _read_receipt(path)
        with open(path, encoding='utf-8', errors='replace') as f:
            current = ledger.content_fingerprint(f.read())
    except (OSError, ValueError):
        return False
    if not isinstance(receipt, dict) or not fm.get('checkpoint_id'):
        return False
    fingerprint = receipt.get('fingerprint')
    return (receipt.get('checkpoint_id') == fm['checkpoint_id'] and isinstance(fingerprint, str)
            and fingerprint != current and ledger.valid_seal(receipt, fm['checkpoint_id'], fingerprint))


OWNED_SELECTIONS = ('ask', 'newest')
JUST_PARKED_SECONDS = 3600  # 736cdaab: park, /clear and continue happen within this window


def _saved_age(item, now):
    """Seconds since the checkpoint's frontmatter `created`; inf when unparseable."""
    try:
        return now - datetime.fromisoformat(item.get('created') or '').timestamp()
    except (ValueError, TypeError, OverflowError):
        return float('inf')


def just_parked(mine, terminal, now=None):
    """The one owned checkpoint this terminal just parked, else None (736cdaab).

    Eligible only when the newest owned checkpoint records this terminal (not
    legacy session-only ownership), was saved within JUST_PARKED_SECONDS, and is
    the only owned one inside that window. Two fresh parks stay ambiguous; a
    foreign checkpoint is never in `mine`, so a newer foreign park changes nothing.
    """
    if len(mine) < 2 or not terminal:
        return None
    now = time.time() if now is None else now
    fresh = [h for h in mine if 0 <= _saved_age(h, now) <= JUST_PARKED_SECONDS]
    if len(fresh) != 1 or fresh[0] is not mine[0] or mine[0].get('terminal') != terminal:
        return None
    return mine[0]


def owned_selection(root):
    """How several open checkpoints of this terminal are chosen: 'ask' (default) or 'newest'.

    HANDOFF_OWNED_SELECTION wins over `owned_selection` in ~/.context-watch/thresholds.json;
    a project file cannot loosen this consent setting. Any other value means 'ask'.
    """
    value = os.environ.get('HANDOFF_OWNED_SELECTION') or project_setting(root, 'owned_selection', str, user_only=True)
    return value if value in OWNED_SELECTIONS else 'ask'


def session_lineage(root, session):
    """Sessions `session` descends from by /clear (G30): recorded at SessionStart
    clear, else read from the transcript the session note names."""
    if not session:
        return []
    note = ledger.read_session_note(root, session=session)
    lineage = note.get('lineage')
    if isinstance(lineage, list):
        return [s for s in lineage if isinstance(s, str) and s]
    return handoff_identity.clear_lineage(note.get('transcript_path') or '')


def subagent_resume(root, session, agent_id):
    """G36: the parent, or any session in its /clear lineage, continues a
    subagent's checkpoint by agent_id. The first session to ask claims it; the
    subagent's own session need not be live."""
    if not agent_id or not re.fullmatch(r'[A-Za-z0-9_-]+', agent_id):
        return dict(outcome='invalid', action='Pass the agent_id the subagent notice named (letters, digits, - and _ only).')
    candidates = [session] + [s for s in session_lineage(root, session) if s != session]
    for parent in candidates:
        path = handoff_identity.subagent_checkpoint_path(agent_id, parent)
        if not os.path.isfile(path):
            continue
        claim = os.path.splitext(path)[0] + '.claim.json'
        try:
            # O_EXCL: two parents racing for one subagent cannot both continue it.
            fd = os.open(claim, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as f:
                json.dump(dict(session=session, at=datetime.now().isoformat(timespec='seconds')), f)
        except FileExistsError:
            try:
                with open(claim) as f:
                    holder = json.load(f).get('session')
            except (OSError, ValueError, AttributeError):
                holder = None
            if holder != session:
                return dict(outcome='claimed', path=path, claimed_by=holder,
                            action='Another session already continues this subagent; do not resume it here.')
        with open(path, encoding='utf-8') as f:
            body = f.read()
        return dict(outcome='resumed', path=path, parent_session=parent, body=body,
                    next_step=section(body, 'Next steps'),
                    action="Continue with the subagent's ## Next steps, or hand them to a fresh subagent.")
    return dict(outcome='none', action='No checkpoint for this subagent under this session or its /clear lineage.')


def lineage_gap(root, session):
    """G30: when this session's /clear lineage last resumed a checkpoint and saved
    nothing after it, {resumed_by, resumed, path, topic, text}; else None."""
    lineage = session_lineage(root, session)
    if not lineage:
        return None
    rows = ledger._records(root)
    resumes = [r for r in rows if r['fm'].get('resumed_by') in lineage and r['fm'].get('resumed')]
    if not resumes:
        return None
    last = max(resumes, key=lambda r: r['fm']['resumed'])
    since = last['fm']['resumed']
    if any(r['fm'].get('session_id') in lineage and (r['fm'].get('created') or '') > since for r in rows):
        return None
    text = ('The session before /clear ran without a checkpoint since %s: %s last resumed %s (topic %s) and '
            'nothing in this lineage saved after it, so its later work is only in git and the board. Read '
            'git log and the board for it; do not adopt another session\'s checkpoint.'
            % (since, last['fm']['resumed_by'], last['path'], last['topic']))
    return dict(resumed_by=last['fm']['resumed_by'], resumed=since, path=last['path'], topic=last['topic'],
                lineage=lineage, text=text)


def lookup(root='.', max_age=14, offset=0, topic=None, terminal=None, session=None, auto_close=False):
    """Open handoffs for a choose/listing. auto_close (explicit listings only, never
    hooks or resume) first retires checkpoints whose ticket is done and landed (#162)."""
    closed = []
    if auto_close:
        import handoff_autoclose
        closed = handoff_autoclose.sweep(handoff_identity.project_root(root))
    stats = {}
    items = ledger.scan(root, max_age, stats)
    hidden = 0
    if terminal:
        hidden = sum(1 for h in items if h.get('terminal') != terminal)
        items = [h for h in items if h.get('terminal') == terminal]
    if topic is not None:
        items = [h for h in items if h['topic'] == topic or os.path.realpath(h['path']) == os.path.realpath(topic)]
    current = terminal_id()
    session = session or default_session(root)
    lineage = session_lineage(root, session)
    for h in items:
        # A recorded terminal takes precedence; legacy untagged ownership can
        # be established only by the actual current session, never by absence.
        h['mine'] = ((bool(current) and h['terminal'] == current if h.get('terminal')
                      else bool(session) and h.get('session_id') == session)
                     or h.get('session_id') in lineage)  # G30: saved before this session's /clear
    items.sort(key=lambda h: not h['mine'])  # stable: newest-first within each group
    mine = [h for h in items if h['mine']]
    # A missing own checkpoint must not make foreign or unowned work
    # become the implicit recovery target. Explicit path selection still works.
    sole = items[0] if len(items) == 1 else None
    newest_owned = len(mine) > 1 and owned_selection(root) == 'newest'
    parked = None if newest_owned else just_parked(mine, current)
    selected = (mine[0]['path'] if len(mine) == 1 or newest_owned or parked else sole['path']
                if sole and not current else None)
    outcome = ('error' if stats['errors'] else 'incomplete' if stats['incomplete'] else 'available' if items else
               'claimed' if stats['claimed'] else 'stale' if stats['stale'] else 'none')
    actions = {
        'incomplete': 'Select an incomplete publication for recovery.',
        'none': 'No open handoff found. Continue the current task; for an explicit retrieval request report this result. Use history to inspect closed work.',
        'claimed': 'The handoff is held by another session. Continue unrelated work or wait for release; do not adopt it.',
        'stale': 'Only stale handoffs remain. Run lookup --max-age-days 9999 to select one explicitly.',
        'error': 'Handoff lookup failed. Report the unreadable locations; do not treat this as absence or adopt a possibly stale record.',
        'available': 'Select a handoff, then prepare it. Retrieval alone does not authorize executing its next steps.',
    }
    result = dict(outcome=outcome, action=actions[outcome], items=items[max(0, offset):max(0, offset)+5], total=len(items),
                  stale=stats['stale'], claimed=stats['claimed'], incomplete=stats['incomplete'], errors=stats['errors'][:5])
    if outcome == 'incomplete':
        result['recovery'] = [publication_recovery(root, p) for p in stats['incomplete_paths'][:5]]
        result['action'] = result['recovery'][0]['text']
    if selected:
        result['selected'] = selected
    if newest_owned or parked:
        result['selection'] = 'newest_owned' if newest_owned else 'just_parked'
        result['alternatives'] = mine[1:6]
        result['alternatives_total'] = len(mine) - 1
    if closed:
        result['auto_closed'] = closed
    if hidden:
        result['other_sessions'] = hidden
        if outcome == 'none':
            result['action'] = ('No handoff for this terminal; %d open handoff(s) belong to other sessions '
                                '(run lookup to list them). Continue the current task; do not adopt them automatically.' % hidden)
    return result


RECOMMENDED_DOCUMENT_BYTES = 24_000


def project_setting(root, key, kind, user_only=False):
    """A typed key from ~/.context-watch/thresholds.json overridden by <root>/.context-watch.json."""
    value = None
    paths = (os.path.join(os.path.expanduser('~'), '.context-watch', 'thresholds.json'),
             os.path.join(root, '.context-watch.json'))
    for path in paths[:1] if user_only else paths:
        try:
            data = load_state_json(path)
            if isinstance(data, dict) and type(data.get(key)) is kind:
                value = data[key]
        except (OSError, ValueError):
            continue
    return value


def workspace_changes_hash(root):
    """Bounded Git working-file evidence; unknown evidence never proves progress."""
    listed = workspace.changed_files(root)
    if listed is None:
        return ''
    try:
        if len(listed) > 200_000:
            return ''
        digest = hashlib.sha256()
        total = 0
        for raw in sorted(set(listed.split(b'\0')) - {b''}):
            name = os.fsdecode(raw)
            if name.endswith('/') or name.split('/')[0] in ('.handoffs', '.agentsroom', '.git'):
                continue
            path = os.path.join(root, name)
            if os.path.islink(path):
                data = os.fsencode(os.readlink(path))
            elif not os.path.exists(path):
                data = b'<deleted>'
            else:
                with open(path, 'rb') as f:
                    data = f.read(2_000_001)
            total += len(data)
            if total > 2_000_000:
                return ''
            digest.update(raw + b'\0' + hashlib.sha256(data).digest())
        return digest.hexdigest()
    except OSError:
        return ''


def audit_source_lines(root, path, remaining):
    """Read a bounded regular file below root without following any symlink.

    Each path component is opened relative to the preceding directory descriptor.
    Return (line count, bytes read); inaccessible/nonregular paths cannot ground an anchor.
    """
    import stat
    from contextlib import ExitStack
    parts = path.split('/')
    if any(part in ('', '.', '..') for part in parts):
        return 0, 0
    try:
        with ExitStack() as stack:
            def opened(name, flags, **kwargs):
                fd = os.open(name, flags | os.O_NOFOLLOW, **kwargs)
                stack.callback(os.close, fd)
                return fd
            directory = opened(root, os.O_RDONLY | os.O_DIRECTORY)
            for part in parts[:-1]:
                directory = opened(part, os.O_RDONLY | os.O_DIRECTORY, dir_fd=directory)
            fd = opened(parts[-1], os.O_RDONLY | os.O_NONBLOCK, dir_fd=directory)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return 0, 0
            limit = min(262144, remaining)
            with os.fdopen(os.dup(fd), 'rb', buffering=0) as source:
                data = source.read(limit + 1)
            if len(data) > limit:
                raise ValueError('Audit source read budget exceeded')
            return data.count(b'\n') + bool(data and not data.endswith(b'\n')), len(data)
    except (OSError, NotImplementedError):
        return 0, 0


def audit_anchors(root, body):
    """Bounded declared source evidence, not a semantic verification of findings.

    Only Findings bullets with a relative source path and in-range line count.
    Store anchor identities, so prose rewrites cannot renew evidence.
    Return a capped JSON identity sample and overflow count. Empty strings mean
    unknown; JSON [] with zero overflow is a known empty baseline.
    """
    if len(body.encode('utf-8')) > 65536:
        return '', ''
    anchors, sources, remaining = set(), {}, 1048576
    findings, fence = False, None
    for line in body.splitlines():
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if fence:
            continue
        if line.startswith('## '):
            findings = bool(re.fullmatch(r'## Findings(?: .*)?', line))
        if not findings:
            continue
        match = re.fullmatch(r'- `([\w.-]+(?:/[\w.-]+)*):([1-9][0-9]*)`: (\S.*)', line)
        if match and len(line.encode('utf-8')) <= 1024:
            if match[1] not in sources:
                try:
                    sources[match[1]], used = audit_source_lines(root, match[1], remaining)
                except ValueError:
                    return '', ''
                remaining -= used
            if int(match[2]) > sources[match[1]]:
                continue
            anchor = match[1] + ':' + match[2]
            anchors.add(hashlib.sha256(anchor.encode('utf-8')).hexdigest())
    return json.dumps(sorted(anchors)[:64]), str(max(0, len(anchors) - 64))


def save_progress(root, current, continuity, previous, baseline=False):
    """Changed draft hash AND changed register, commits, files, or new audit anchors.

    The caller supplies a trusted same-topic pressure predecessor, or with baseline=True
    the checkpoint this session resumed under a valid transfer receipt.
    Missing legacy evidence is unknown, not progress. Register ordering is immaterial.
    """
    # baseline: previous is the checkpoint this session resumed; topic/reason need not match.
    eligible = bool(previous) and (baseline or (previous.get('topic') == current.get('topic')
                and previous.get('reason') == current.get('reason') == 'context-pressure'))
    changed = eligible and bool(previous.get('content_hash')) and previous['content_hash'] != current['content_hash']
    try:
        register_changed = eligible and sorted(continuity_items(continuity), key=lambda x: x['id']) != sorted(
            continuity_items(json.loads(previous.get('continuity', '[]'))), key=lambda x: x['id'])
    except (ValueError, TypeError, RecursionError):
        register_changed = False  # Malformed evidence is unknown, never progress.
    def anchors(fields):
        try:
            value = json.loads(fields.get('audit_anchors', ''))
            overflow = str(fields.get('audit_anchor_overflow', '0'))
            if (isinstance(value, list) and len(value) <= 64 and all(
                    isinstance(v, str) and re.fullmatch(r'[0-9a-f]{64}', v) for v in value)
                    and len(set(value)) == len(value)
                    and re.fullmatch(r'0|[1-9][0-9]{0,4}', overflow)
                    and (overflow == '0' or len(value) == 64)):
                return len(value) + int(overflow)
        except (ValueError, TypeError, RecursionError):
            pass
        return None
    old_anchors, new_anchors = anchors(previous), anchors(current)
    audit_changed = (eligible and old_anchors is not None and new_anchors is not None
                     and new_anchors > old_anchors)
    before, after = previous.get('workspace_changes_hash'), current.get('workspace_changes_hash')
    files_changed = eligible and bool(before) and bool(after) and before != after
    commits = False
    if eligible:
        old = previous.get('git', '').rsplit('@', 1)[-1]
        new = current.get('git', '').rsplit('@', 1)[-1]
        if old != new and re.fullmatch(r'[0-9a-f]{7,64}', old) and re.fullmatch(r'[0-9a-f]{7,64}', new):
            commits = workspace.is_ancestor(root, old, new)
    return dict(present=bool(changed and (register_changed or commits or files_changed or audit_changed)),
                predecessor_known=bool(eligible), content_changed=bool(changed),
                continuity_changed=bool(register_changed), new_commits=commits,
                files_changed=bool(files_changed), audit_changed=bool(audit_changed))


def predecessor_progress(root, fields, continuity):
    predecessor = fields.get('predecessor')
    prior = Record.load_trusted(predecessor) if predecessor else None
    previous = prior.fm if prior else {}
    return save_progress(root, fields, continuity, previous)


def restart_guard(root, session, topic=None, records=None, pressure=True, progress=None):
    """Conservative restart-intent budget, isolated to the current terminal.

    Saved intents are observable; the host's actual restart counter is not.
    Never claim these counts include restarts performed outside this kit.
    """
    import time
    now = time.time()
    note = ledger.read_session_note(root, session=session)
    terminal = terminal_id()
    rows = records if records is not None else ledger._records(root)
    own = [r for r in rows if (r['fm'].get('terminal') == terminal if terminal else
                              r['fm'].get('session_id') == session)
           and r['record'].trusted()]
    def age(value):
        try:
            return now - datetime.fromisoformat(value).timestamp()
        except (ValueError, TypeError):
            return float('inf')
    recent = [r for r in own if 0 <= age(r['fm'].get('created')) < 3600]
    intents = [r for r in recent if r['fm'].get('restart_intent') == 'agents_restart'
               or ('restart_intent' not in r['fm'] and r['fm'].get('reason') == 'context-pressure'
                   and not r['record'].paused)]
    transfers = [r for r in rows if r['fm'].get('resumed_by') == session
                 and r['record'].trusted()]
    last_transfer = min(transfers, key=lambda r: age(r['fm'].get('resumed')), default=None)
    latest_pressure = min((r for r in recent if r['fm'].get('reason') == 'context-pressure'),
                          key=lambda r: age(r['fm'].get('created')), default=None)
    topic = (topic or note.get('resumed_topic') or (last_transfer['topic'] if last_transfer else None)
             or (latest_pressure['topic'] if latest_pressure else None))
    same = [r for r in recent if r['fm'].get('reason') == 'context-pressure' and topic and r['fm'].get('topic') == topic
            and age(r['fm'].get('created')) < 1800]
    resumed_at = note.get('resumed_at')
    elapsed = now - resumed_at if type(resumed_at) in (int, float) else None
    if elapsed is None and last_transfer:
        elapsed = age(last_transfer['fm'].get('resumed'))
    reasons = []
    if pressure and elapsed is not None and 0 <= elapsed < 600:
        reasons.append('rapid-resume')
    if pressure and len(same) >= 2:
        reasons.append('repeated-topic')
    # Invalid-timing gate: a stamp more than `skew` in the future (clock moved
    # back) drops out of `recent`, so the budget and cooldown below would fail
    # open. Distrust the timing and pause instead (#87 finding 1). age() is inf
    # for a malformed stamp, so only future stamps trip this; malformed ones
    # never count as recent, as before.
    skew = 60
    invalid_timing = []
    if os.environ.get('AGENTSROOM_AGENT_ID'):
        invalid_timing = [dict(path=r.get('path'), created=r['fm'].get('created'))
                          for r in own if -age(r['fm'].get('created')) > skew]
        if elapsed is not None and elapsed < -skew:
            invalid_timing.append(dict(path=None, resumed_at=resumed_at if resumed_at is not None
                                       else (last_transfer or {}).get('fm', {}).get('resumed')))
    if invalid_timing:
        reasons.append('invalid-timing')
    if os.environ.get('AGENTSROOM_AGENT_ID') and len(intents) >= 5:
        reasons.append('restart-budget')
    if os.environ.get('AGENTSROOM_AGENT_ID') and any(
            r['fm'].get('session_id') != session and age(r['fm'].get('created')) < 120 for r in intents):
        reasons.append('restart-cooldown')
    # An orchestrator topic resumes itself by design: the soft reasons never pause it.
    # The hard restart limits are not affected.
    topics = project_setting(root, 'continuous_topics', list) or []
    continuous = bool(topic) and topic in [t for t in topics if isinstance(t, str)]
    pause_reasons = [r for r in reasons if r in ('restart-budget', 'restart-cooldown', 'invalid-timing')
                     or (progress is not None and not progress['present'] and not continuous)]
    return dict(reasons=reasons, pause_reasons=pause_reasons, invalid_timing=invalid_timing, continuous_topic=continuous, progress=progress, seconds_since_resume=round(elapsed) if elapsed is not None else None,
                topic_saves_30m=len(same), restart_intents_1h=len(intents),
                startup_input_tokens=note.get('startup_input_tokens'),
                observed_input_tokens=note.get('observed_input_tokens'),
                resume_delivery_tokens=note.get('resume_delivery_tokens'))


def _transition(root, guard=None, path=None, session=None):
    """What ends this session after a save, deduced from the environment and config."""
    # One rule with the watcher (mandatory_gate.auto_setting): an invalid v3
    # timing config is off, HANDOFF_AUTO wins, a project may disable auto but
    # never enable it. Unset means on inside AgentsRoom (its restart is safe and
    # rate-limited by the app), off elsewhere.
    import mandatory_gate
    import context_watch
    project_root = mandatory_gate.project_root(root)
    try:
        project = load_state_json(os.path.join(project_root, '.context-watch.json'))
    except (OSError, ValueError):
        project = {}
    if not isinstance(project, dict):
        project = {}
    # Same timing inputs as the watcher: the model/window it recorded for this
    # session (mandatory_gate.v3_inputs); none recorded means none (#87 r3 F1).
    note = ledger.read_session_note(root, session=session) if session else {}
    model, window = mandatory_gate.v3_inputs(note.get('model'), note.get('window'),
                                             note.get('window_source'))
    timing_error = (mandatory_gate.timing_error(project, project_root, context_watch, model, window)
                    if project.get('handoff_v3') is True else None)
    setting = mandatory_gate.auto_setting(project, project_root, context_watch, model, window)
    auto = setting if setting is not None else bool(os.environ.get('AGENTSROOM_AGENT_ID'))
    if auto and guard and guard['pause_reasons']:
        return dict(kind='paused', diagnostics=guard, action=(
            'Automatic handoff paused: %s. The saved checkpoint remains open. '
            'Stop and report session thrashing with these diagnostics. After reducing re-entry context '
            'or waiting for the restart budget, start a fresh session and explicitly ask to '
            'continue the handoff. If a host restart is refused, keep this checkpoint open; '
            'report the refusal and use the same manual continuation, without retrying the restart.%s'
            % (', '.join(guard['pause_reasons']), ''.join(
                ' Invalid timing: %s stamped %s (in the future).' % (
                    t.get('path') or 'session note', t.get('created') or t.get('resumed_at'))
                for t in guard.get('invalid_timing') or ()))))
    if auto and os.environ.get('AGENTSROOM_AGENT_ID'):
        return dict(kind='agents_restart', requires_preflight=True, action=(
            'Settle and inventory every worker you delegated (agents_spawned_list includeClosed:true, mailbox '
            'and continuity delegations; each as {id, report:{path,sha256}}), check live holds/needsInput, then run '
            '%s. Pass '
            '--workers \'[]\' when nothing is outstanding; a settled worker with no report file is '
            '{id, settled: true, report: null}; a mailbox delegation still in flight is '
            '{"id": "<name>", "state": "in_flight", "via": "mailbox"}. Omitting --workers blocks with worker-inventory-unknown. Only outcome: ready and dispatch: true permit calling AgentsRoom '
            'agents_restart for agent %s as the final tool action with the returned restart_prompt, never bare '
            '"%s"; then end the turn. Blocked means manual fresh-session continuation; pending intent requires '
            'reconciliation, never redispatch. Preserve human holds and worker results.')
            % (command_template(
                   os.path.join(hooks_dir(), 'restart_preflight.py'),
                   ('restart', '--root', os.path.realpath(handoff_identity.project_root(root)))
                   + (('--path', os.path.realpath(path)) if path is not None else ()),
                   "--workers '<JSON list>' --host-capable [--hold]"),
               os.environ['AGENTSROOM_AGENT_ID'].strip(), AGENTSROOM_RESTART_PROMPT))
    if auto and os.environ.get('HANDOFF_RUN_ID'):
        return dict(kind='runner', action='Stop now; the auto runner starts the next session and resumes.')
    if auto and handoff_identity.herdr_pane():
        return dict(kind='herdr', action='Stop now; the Stop hook types /clear and resume into this Herdr pane.')
    if auto and os.environ.get('TMUX_PANE'):
        return dict(kind='tmux', action='Stop now; the Stop hook types /clear and resume into this pane.')
    if auto:
        off = ''
    elif timing_error:
        off = (' Automatic handoff is off: invalid mandatory configuration in %s: %s. '
               'Fix it to re-enable automatic continuation.'
               % (os.path.join(project_root, '.context-watch.json'), timing_error))
    else:
        off = (' Automatic handoff is off: set "auto": true in ~/.context-watch/thresholds.json'
               ' (or HANDOFF_AUTO=1) to make the next save restart the session itself.')
    if auto or _truthy(os.environ.get('AUTORESUME')) or _truthy(os.environ.get('CONTEXT_WATCH_AUTORESUME')):
        return dict(kind='clear', action='Tell the user to type /clear; the cleared session resumes this handoff.' + off)
    return dict(kind='new-session', action='Tell the user to start a new session in this project and ask it to resume.' + off)


def transition(root, guard=None, path=None, session=None):
    result = _transition(root, guard, path=path, session=session)
    if guard and guard['reasons']:
        result['diagnostics'] = guard
        if not guard['pause_reasons']:
            result['warning'] = 'Thrash warning: %s; checkpoint progress permits automatic continuation.' % ', '.join(guard['reasons'])
            result['action'] = result['warning'] + ' ' + result['action']
    return result


def predecessor_project(predecessor):
    """The project recorded in a predecessor checkpoint, or ''."""
    try:
        text = read_text(os.path.expanduser(predecessor))
    except (OSError, ValueError):
        return ''
    return Record(predecessor, text).get('project', '')


def keep_out_of_git(directory):
    """Checkpoints stay out of Git by default: a .handoffs folder gets a
    .gitignore of '*'. An existing one is never touched, so emptying it is the
    durable opt-out; a deleted one returns on the next save. Best effort."""
    if os.path.basename(os.path.normpath(directory)) != '.handoffs':
        return
    try:
        fd = os.open(os.path.join(directory, '.gitignore'),
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o644)
    except OSError:
        return
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write('*\n')


def publish(path, text):
    """Exclusive atomic publication; a crash never leaves a partial .md file."""
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    keep_out_of_git(directory)
    fd, temporary = tempfile.mkstemp(prefix='.checkpoint-', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.link(temporary, path)
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        os.unlink(temporary)


def _listed(value):
    if isinstance(value, list):
        value = ', '.join(dict.fromkeys(value))
    return value if isinstance(value, str) else None


def checkpoint_metadata_refusal(document):
    """A refusal when a draft's ticket/base/role is malformed, else None (format only).

    The ticket's format is checked; its existence is not, since the backlog is
    not stored locally. The base is resolved later, by resolve_base, and only for
    a new write: a retry of a saved checkpoint must finish even if the commit is gone."""
    for key in METADATA_FORMATS:
        problem = metadata_problem(key, document.get(key, ''))
        if problem:
            return dict(outcome='invalid', action=problem + ' Nothing was saved.')
    return None


def resolve_base(root, base):
    """(refusal or None, full sha or ''): the submitted base must name exactly one commit itself.

    A sha prefix that resolves to a different object (a tag sha, or a hex-looking
    ref name git resolves before short shas) is refused."""
    if not base:
        return None, ''
    full = workspace.resolve_commit(root, base)
    if not full or not full.startswith(base):
        return dict(outcome='invalid', action=(
            'Invalid base %s: no single commit with that sha exists in %s (or it is not a Git repository, '
            'or the value names a tag or ref rather than a commit). Supply an existing, unambiguous commit sha, '
            'or omit base. Nothing was saved.' % (base, root))), ''
    return None, full


def _front_matter_matches(root, document, record):
    """True when the stored metadata is what save would write for this document.
    A verify the document omitted may only be the user-level default or the trusted predecessor's."""
    fm = record['fm']
    held = Record.load_trusted(fm['predecessor']) if fm.get('predecessor') else None
    prior = held.fm if held else {}
    effective = continuation_document(document, prior)
    for key in ('skills', 'references', 'optional_references', 'verify_baseline', 'ticket', 'role'):
        if fm.get(key, '') != _listed(effective.get(key, '')):
            return False
    # The header holds the full sha of the (possibly abbreviated) submitted base.
    submitted = document.get('base', '')
    if not (fm.get('base', '').startswith(submitted) if submitted else not fm.get('base')):
        return False
    if fm.get('suggested_skills', '') != (_listed(document.get('suggested_skills')) or ''):
        return False
    if json.loads(fm.get('continuity', '[]')) != effective['continuity']:
        return False
    allowed = {_listed(document.get('verify', '')) or None}
    if not document.get('verify'):
        allowed = {'', project_setting(root, 'verify', str, user_only=True) or ''}
        predecessor = fm.get('predecessor')
        if predecessor:
            prior = next((r for r in ledger._records(root, []) if os.path.realpath(r['path']) == os.path.realpath(predecessor)), None)
            if prior and prior['record'].trusted():
                allowed.add(prior['fm'].get('verify', ''))
    return fm.get('verify', '') in allowed


def resumed_holder(root, path, fm):
    """Local receipt proves who performed the latest transfer, not who saved it."""
    try:
        receipt = read_receipt(root, fm.get('resumed_by', ''), path)
        if (valid_transfer_receipt(root, fm.get('resumed_by', ''), path, receipt)
                and os.path.realpath(receipt['path']) == os.path.realpath(path)
                and receipt['fingerprint'] == snapshot(path)
                and receipt.get('acknowledged_at') == fm.get('resumed')
                and receipt.get('verified')):
            return receipt
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def owns_transfer(root, path, fm, session):
    holder = resumed_holder(root, path, fm)
    # A terminal is the stronger identity: a shared runner cannot override a
    # different terminal's transfer.
    if holder.get('terminal'):
        if terminal_id() and holder['terminal'] == terminal_id():
            return True
        # #14: Herdr can renumber a terminal after /clear. The sealed holder session
        # still owns it when this terminal's hooks attest it; a bare --session never does.
        return bool(session) and holder.get('session_id') == session and session in (
            handoff_identity.terminal_session(root), handoff_identity.host_session())
    runner = os.environ.get('HANDOFF_RUN_ID', '')
    if holder.get('runner_id'):
        return bool(runner) and holder['runner_id'] == runner
    if not holder and fm.get('transfer_receipt'):
        # This kit wrote a signed receipt at acknowledgement; without a usable
        # one the holder is untraceable, never inferred from a session ID.
        return False
    return fm.get('resumed_by') == session  # true legacy transfer: no receipt was ever written


def original_retry_session(root, session, request_id):
    """True when SESSION/REQUEST_ID name an interrupted save published from this terminal.

    The hook pointer normally wins over an explicit --session; only a retry of the exact
    unpublished checkpoint the same terminal wrote may keep its original saving identity.
    """
    terminal = terminal_id()
    if not session or not request_id or not terminal:
        return False
    try:
        root = handoff_identity.project_root(root)
        identity = hashlib.sha256((os.path.realpath(root) + '\0' + session + '\0' + request_id).encode()).hexdigest()
        return any(r['fm'].get('checkpoint_id') == identity and r['fm'].get('status') == 'unpublished'
                   and r['fm'].get('session_id') == session and r['fm'].get('terminal') == terminal
                   for r in ledger._records(root, []))
    except (OSError, ValueError):
        return False  # Unreadable state keeps hook identity; save itself reports the failure.


def project_hook_snapshot(workspace):
    """Hash project-scope config bytes; missing files are part of the baseline."""
    result = {}
    for name in ('.claude/settings.json', '.claude/settings.local.json'):
        path = os.path.join(workspace, name)
        try:
            with open(path, 'rb') as stream:
                result[name] = hashlib.sha256(stream.read()).hexdigest()
        except FileNotFoundError:
            result[name] = None
    return result


INBOX_FIRST = ('Read your AgentsRoom inbox with agents_read_inbox and handle relevant pending mail '
               'before continuing the saved work.')


def inbox_document(root, document):
    """Persist a mail-check obligation, without inventing an unread count."""
    terminal = terminal_id()
    agentsroom = bool(os.environ.get('AGENTSROOM_AGENT_ID') or (
        terminal and os.path.isfile(os.path.join(root, '.agentsroom', 'sessions', terminal + '.json'))))
    if not agentsroom:
        return document
    updated = dict(document)
    items = continuity_items(document.get('continuity', []))
    updated['continuity'] = [item for item in items if item['id'] != 'agentsroom-inbox'] + [dict(
        id='agentsroom-inbox', status='open',
        text='Pending mail status unknown; read agents_read_inbox first on successor continuation.')]
    body = document.get('body')
    if isinstance(body, str):
        import re
        heading = re.search(r'^## Next steps(?:[ \t][^\n]*)?$\n', body, re.M)
        if heading:
            before, after = body[:heading.end()], body[heading.end():]
            if not after.lstrip().startswith(INBOX_FIRST):
                updated['body'] = before + INBOX_FIRST + '\n' + after.lstrip('\n')
    return updated


NOTE_RULE = ' Record later facts with `note`; never edit .handoffs/*.md.'


def _retry_fold(locks, record):
    """Folded sections a retried successor may legitimately carry: one per prefix
    of the predecessor's valid notes (a crash may precede close()). Returns
    (predecessor, checkpoint_id, notes, candidates) or None without a predecessor."""
    predecessor = record['fm'].get('predecessor')
    if not predecessor or not os.path.isfile(predecessor):
        return None
    locks.enter_context(ledger.locked(handoff_notes.sidecar_path(predecessor)))
    pred_id = Record.load(predecessor).fm.get('checkpoint_id', '')
    state = handoff_notes.read(predecessor, pred_id)
    return predecessor, pred_id, state, [handoff_notes.render(state['notes'][:k])[0] for k in range(len(state['notes']) + 1)]


def save(root, session, request_id, document):
    root = os.path.realpath(handoff_identity.project_root(root))
    prune_publication_intents(root)
    if not isinstance(document, dict):
        raise ValueError('Draft must be a JSON object.')
    document = inbox_document(root, document)
    continuity_items(document.get('continuity', []))
    topic = document.get('topic', '')
    slug_warning = []
    if isinstance(topic, str) and topic and not (len(topic) <= 80 and ledger.TOPIC_RE.fullmatch(topic)):
        slug = ledger.slugify_topic(topic)
        if slug:
            slug_warning = ['Topic %r is not kebab-case; saved as slug %r.' % (topic[:80], slug)]
            topic = slug
            document = dict(document, topic=slug)
    if not isinstance(topic, str) or len(topic) > 80 or not ledger.TOPIC_RE.fullmatch(topic):
        return dict(outcome='invalid', action='Supply a short kebab-case topic (lowercase letters, digits and hyphens, for example fix-login-bug).')
    body = document.get('body', '')
    if not isinstance(body, str):
        return dict(outcome='invalid', action='Supply a Markdown body.')
    problems = ledger._problems('---\nstatus: open\n---\n' + body, {'status':'open'})
    if not body.strip() or problems:
        return dict(outcome='invalid', problems=problems[:8], action='Keep the previous checkpoint and draft. Repair the named document problems and retry.')
    refusal = checkpoint_metadata_refusal(document)
    if refusal:
        return refusal
    identity = hashlib.sha256((os.path.realpath(root) + '\0' + session + '\0' + request_id).encode()).hexdigest()
    fingerprint = hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()
    from contextlib import ExitStack
    with ExitStack() as locks:
        locks.enter_context(ledger.locked(handoff_identity.publisher_lock_path(root)))
        errors = []
        records = ledger._records(root, errors)
        if errors:
            return dict(outcome='blocked', action='Restore read access before saving; a prior checkpoint or retry may be hidden.', errors=errors[:5])
        for record in records:
            if record['fm'].get('checkpoint_id') == identity:
                if record['fm'].get('content_hash') != fingerprint:
                    return dict(outcome='conflict', action='This request ID was already saved with different content. Use a new request ID.')
                if record['record'].has_receipt() and not record['record'].published():
                    return dict(outcome='conflict', action='Published checkpoint changed; reconcile it and use a new request ID.')
                # Reconstruct expected content before repairing an interrupted receipt.
                stored = record['text'].split('\n---\n', 1)[-1]
                fold = _retry_fold(locks, record)
                carried = [body + c for c in fold[3]].index(stored) if fold and stored in [body + c for c in fold[3]] else (0 if stored == body else None)
                if carried is None:
                    return dict(outcome='conflict', action='Saved body changed; preserve it and use a new request ID after reconciliation.')
                # Sealing marks the file trusted: its metadata must match what was submitted, not just hash and body.
                if not _front_matter_matches(root, document, record):
                    return dict(outcome='conflict', path=record['path'], action='Saved front matter differs from the submitted checkpoint; it was not sealed. Inspect it, then use a new request ID.')
                write_json(record['path'] + '.published', ledger.seal(identity, snapshot(record['path'])))
                retry_warnings = []
                if fold and fold[2]['closed'] is None:
                    if carried == len(fold[2]['notes']):
                        handoff_notes.close(fold[0], fold[1], record['path'])  # lock held by _retry_fold
                    else:
                        retry_warnings.append('%d predecessor note(s) arrived after this checkpoint was written; they stay open on %s.' % (len(fold[2]['notes']) - carried, fold[0]))
                guard = restart_guard(root, session, topic, [r for r in records if r['path'] != record['path']],
                                      pressure=record['fm'].get('reason') == 'context-pressure',
                                      progress=predecessor_progress(root, record['fm'], json.loads(record['fm'].get('continuity', '[]'))))
                if record['record'].paused:
                    guard['pause_reasons'] = ledger._split_csv(record['record'].paused)
                    guard['reasons'] = list(dict.fromkeys(guard['reasons'] + guard['pause_reasons']))
                next_transition = (dict(kind='none', action='Checkpoint is already transferred or closed; continue current work without restarting.')
                                   if not record['record'].open_strict else transition(root, guard, path=record['path'], session=session))
                return dict(outcome='saved', path=record['path'], checkpoint_id=identity, warnings=retry_warnings,
                            transition=next_transition, action='Checkpoint publication is confirmed; follow transition.action.' + NOTE_RULE)
        refusal, base = resolve_base(root, document.get('base', ''))
        if refusal:
            return refusal
        predecessor = document.get('predecessor')
        resolved = ledger.resolve(topic, root)
        current = resolved['authoritative']
        unfinished = current if resolved['chain'] and resolved['chain'][-1]['status'] == 'unpublished' else None
        if not unfinished and predecessor:
            chain = ledger.resolve(predecessor, root)['chain']
            if chain and chain[-1]['status'] == 'unpublished':
                unfinished = ledger.resolve(predecessor, root)['authoritative']
        if unfinished:
            # A successor of unpublished work would be untrusted lineage that drops its
            # dependencies and register; the interrupted save must finish first.
            recovery = publication_recovery(root, unfinished)
            return dict(outcome='incomplete', path=unfinished, recovery=recovery,
                        action=recovery['text'] + ' Keep this draft, or save independent work under a distinct topic. '
                               'Do not publish a successor of unpublished work.')
        if current and not predecessor:
            # Continuing your own lineage needs no lookup: same session or terminal.
            fm = next((r['fm'] for r in records if r['path'] == current), {})
            if (fm.get('session_id') == session or (terminal_id() and fm.get('terminal') == terminal_id())
                    or (fm.get('status') == 'resumed' and (owns_transfer(root, current, fm, session)
                                                           # an untraceable own transfer gets holder/recovery guidance below
                                                           or fm.get('resumed_by') == session))):
                predecessor = current
        if current and (not predecessor or os.path.realpath(os.path.expanduser(predecessor)) != os.path.realpath(current)):
            return dict(outcome='conflict', path=current, action='This topic already has a checkpoint. Supply its authoritative path as predecessor to continue that lineage, or use a distinct topic for independent work.')
        if predecessor:
            predecessor = os.path.realpath(os.path.expanduser(predecessor))
            record = next((r for r in records if os.path.realpath(r['path']) == predecessor), None)
            if not record or ledger.resolve(record['topic'], root)['authoritative'] != record['path']:
                return dict(outcome='conflict', action='Predecessor is not authoritative in this project. Refresh lookup and select the intended lineage.')
            locks.enter_context(ledger.locked(predecessor))
            ledger._check_owner(predecessor, session)
            # Re-read under the lock: another session may have resumed it; only the resumer may continue it.
            held = Record.load(predecessor).fm
            if held.get('status') == 'resumed' and not owns_transfer(root, predecessor, held, session):
                holder = resumed_holder(root, predecessor, held)
                untraceable = not holder.get('terminal') and not holder.get('runner_id')
                recovery = (dict(command=ledger_command(
                    hooks_dir(), 'recover-transfer', predecessor, '--previous-session', held.get('resumed_by', ''),
                    '--resumed-at', held.get('resumed', ''), '--fingerprint', snapshot(predecessor)),
                    requires='Explicit user confirmation that this terminal performed this exact transfer; then add --confirm-holder.')
                    if untraceable else None)
                if recovery:
                    # No terminal/runner is recorded for the holder, so this terminal cannot be told apart from it and save is refused here.
                    why = ('its transfer receipt is missing or unusable' if not holder
                           else 'its transfer receipt is not tied to any terminal or runner')
                    action = ('Handoff resumed by %s at %s, but %s, so the holder cannot be verified and save is refused. '
                              'If the user confirms this terminal performed that transfer, run the `recovery` command (recover-transfer ... --confirm-holder) in this terminal, then retry the save; '
                              'otherwise do not supersede it.' % (held.get('resumed_by'), held.get('resumed'), why))
                else:
                    action = ('Handoff resumed by %s in terminal %s at %s; do not supersede a different or untraceable holder. Continue in the holding terminal with: %s.'
                              % (held.get('resumed_by'), holder.get('terminal') or 'unknown', held.get('resumed'),
                                 command_template(os.path.join(hooks_dir(), 'handoff_ledger.py'), ('save',), '--input <original-draft.json>')))
                return dict(outcome='conflict', path=predecessor,
                            holder=dict(resumed_by=held.get('resumed_by'), terminal=holder.get('terminal'),
                                        runner_id=holder.get('runner_id'), resumed=held.get('resumed')),
                            recovery=recovery, action=action)
            # Only a command this machine saved is inherited; an untrusted predecessor's would be laundered into a trusted successor.
            if not document.get('verify') and record['record'].trusted():
                document = dict(document, verify=record['record'].get('verify', ''))
        inherited = Record.load_trusted(predecessor) if predecessor else None
        prior = inherited.fm if inherited else {}
        lineage_warning = ([] if not predecessor or prior else
                           ['Predecessor is untrusted (for example abandoned before publication); no skills, references, verify or continuity were inherited. Supply any still-required ones explicitly.'])
        document = continuation_document(document, prior)
        if not document.get('verify'):
            # User-level config only: a repo's .context-watch.json must not choose a command this machine will trust.
            document = dict(document, verify=project_setting(root, 'verify', str, user_only=True) or '')
        note = ledger.read_session_note(root, session=session)
        now = datetime.now()
        fields = dict(topic=topic, created=now.isoformat(timespec='microseconds'), status='open',
                      description=str(document.get('description', ''))[:240],
                      project=root, git=ledger._git_position(root), session_id=session,
                      checkpoint_id=identity, content_hash=fingerprint,
                      trigger_id=note.get('trigger_id', '') if note.get('fired') else '',
                      runner_id=os.environ.get('HANDOFF_RUN_ID', ''),
                      terminal=terminal_id(),
                      reason='context-pressure' if note.get('fired') else 'user-parked')
        if document.get('reason') == 'user-parked':
            fields['reason'] = 'user-parked'
        fields['workspace_changes_hash'] = workspace_changes_hash(root)
        fields['audit_anchors'], fields['audit_anchor_overflow'] = audit_anchors(root, body)
        workspace = os.path.realpath(note.get('cwd') or root)
        fields['workspace'] = workspace
        fields['workspace_git'] = ledger._git_position(workspace)
        fields['project_hooks'] = json.dumps(project_hook_snapshot(workspace), sort_keys=True)

        if predecessor:
            fields['predecessor'] = predecessor
        progress = save_progress(root, fields, document['continuity'], prior)
        if not progress['predecessor_known']:
            # No same-topic pressure predecessor: measure against the checkpoint this session resumed.
            # resumed_by/resumed are outside the MAC, so only a transfer with a valid receipt counts.
            resumed = sorted((r for r in records if r['record'].trusted() and r['fm'].get('resumed_by') == session
                              and r['fm'].get('resumed') and resumed_holder(root, r['path'], r['fm'])
                              and owns_transfer(root, r['path'], r['fm'], session)), key=lambda r: r['fm']['resumed'])
            if resumed:
                progress = save_progress(root, fields, document['continuity'], resumed[-1]['fm'], baseline=True)
        guard = restart_guard(root, session, topic, records, pressure=fields['reason'] == 'context-pressure', progress=progress)
        next_transition = transition(root, guard, session=session)
        fields['restart_intent'] = next_transition['kind']
        if fields['reason'] == 'user-parked' and not fields['trigger_id'] and next_transition['kind'] in ('tmux', 'herdr'):
            # "Session handoff to yourself": the Stop hook clears only after this session's
            # trigger, so a user-parked save in automatic mode fires it on the user's behalf.
            import context_watch
            fields['trigger_id'] = context_watch.arm_parked_trigger(root, session)
        if next_transition['kind'] == 'paused':
            fields['automatic_paused'] = ', '.join(guard['pause_reasons'])
        if guard['reasons']:
            fields['thrash_warning'] = json.dumps(guard, sort_keys=True)
        for key in ('skills', 'references', 'optional_references', 'verify', 'verify_baseline'):
            value = document.get(key, '')
            if isinstance(value, list):
                value = ', '.join(dict.fromkeys(value))
            fields[key] = value
        # Optional header metadata: written only when set, so legacy readers see no change.
        for key, value in (('ticket', document.get('ticket', '')), ('base', base), ('role', document.get('role', ''))):
            if value:
                fields[key] = value
        # Advisory suggestions: written only when supplied, sealed with the content.
        suggested = _listed(document.get('suggested_skills')) or ''
        if suggested:
            fields['suggested_skills'] = suggested
        if document['continuity']:
            fields['continuity'] = json.dumps(document['continuity'], sort_keys=True)
        if predecessor:
            fields['predecessor'] = predecessor
        # #164: registered runs travel with the checkpoint; delivery re-observes them live.
        runs = handoff_runs.snapshot(root, session, terminal_id())
        if runs:
            fields['runs'] = runs
        # #7: Agent-tool subagents travel too, so a successor sees which builders still run.
        subagents = handoff_runs.subagent_snapshot(note.get('transcript_path') or '')
        if subagents:
            fields['subagents'] = subagents
        # G31: the seat this session holds travels, so resume names the takeover step.
        seat = handoff_identity.seat_holder(root, [session])
        if seat:
            fields['pullboard_seat'] = seat
        if any(not isinstance(v, str) or '\n' in v or '\r' in v for v in fields.values()):
            return dict(outcome='invalid', action='Metadata values must be single-line strings or lists of strings.')
        carried = None
        if predecessor:
            # Always lock, even before a sidecar exists: a note racing this fold either
            # lands before the read (and is carried) or sees the closed sidecar.
            locks.enter_context(ledger.locked(handoff_notes.sidecar_path(predecessor)))
            carried = handoff_notes.read(predecessor, prior.get('checkpoint_id') or Record.load(predecessor).fm.get('checkpoint_id', ''))
            if carried['closed'] is not None:
                carried = None
        folded = handoff_notes.render(carried['notes'])[0] if carried else ''
        text = '---\n' + ''.join('%s: %s\n' % pair for pair in fields.items()) + '---\n' + body + folded
        filename = now.strftime('%Y%m%d-%H%M%S-') + topic + '-' + identity[:12] + '.md'
        destinations = list(dict.fromkeys([ledger.save_path(root), ledger._fallback_dir(root)] + (
            [os.path.join(root, '.handoffs')] if ledger.handoffs_dir_usable(root) or not os.path.lexists(os.path.join(root, '.handoffs')) else [])))
        failures = []
        for directory in destinations:
            path = os.path.join(directory, filename)
            try:
                # Durable intent precedes the document. Recovery does not depend
                # on a remembered request id or a temporary author draft.
                recovery_id = hashlib.sha256((os.path.realpath(root) + '\0' + os.path.realpath(path)).encode()).hexdigest()
                intent_warning = []
                digest = hashlib.sha256(text.encode()).hexdigest()
                try:
                    write_json(recovery_path(root, path), dict(path=os.path.realpath(path), root=root,
                               created_at=time.time(), content_hash=digest,
                               seal=ledger.seal(recovery_id, digest)))
                except OSError:
                    intent_warning.append('Publication recovery intent is unavailable; retain the original request ID and draft for legacy retry.')
                if os.path.join(os.path.realpath(os.path.dirname(directory)), os.path.basename(directory)) == os.path.join(os.path.realpath(root), '.handoffs'):
                    # 887c009c: create it 0o700 and re-check right before writing, so a
                    # .handoffs planted at a temp base after the destination check is refused.
                    handoff_identity.local_state_dir(os.path.realpath(root), '', create=True)
                publish(path, text)
                write_json(path + '.published', ledger.seal(identity, ledger.content_fingerprint(text)))
                note_warning = []
                if carried is not None:
                    try:
                        handoff_notes.close(predecessor, Record.load(predecessor).fm.get('checkpoint_id', ''), path)
                    except (OSError, ledger.ConflictError):
                        note_warning.append('Predecessor notes were carried but its notes sidecar could not be closed.')
                # The successor's predecessor field is the committed lineage record.
                # Old-file cleanup is optional and never makes a saved successor vanish.
                warnings = intent_warning + lineage_warning + slug_warning + note_warning
                if len(body.split()) > ledger.RECOMMENDED_WORDS or len(text.encode()) > RECOMMENDED_DOCUMENT_BYTES:
                    warnings.append('Checkpoint exceeds the recommended 1500 words / 24000 bytes; keep essential context and consider optional background references.')
                if re.search(r'\b(?:re[- ]?read|read\s+the\s+(?:whole|entire)|load\s+(?:the\s+)?skill)\b', body, re.I):
                    warnings.append('Potential expensive re-entry read: state when it is needed, carry the minimal commands, and defer background docs/skills until the action needs them.')
                for spec in ledger._split_csv(fields.get('references', '')):
                    excerpt = re.search(r'#L(\d+)-L(\d+)$', spec)
                    if excerpt and int(excerpt[2]) - int(excerpt[1]) + 1 > 80:
                        warnings.append('Required excerpt exceeds the recommended 80 lines: %s; keep necessary content and defer background to optional_references.' % spec)
                return dict(outcome='saved', path=path, checkpoint_id=identity, warnings=warnings, transition=transition(root, guard, path=path, session=session),
                            action='Checkpoint is published and discoverable; follow transition.action, then stop.' + NOTE_RULE)
            except OSError as exc:
                if os.path.exists(path):
                    return dict(outcome='blocked', path=path, action='Publication was interrupted after writing the document. Keep the draft and retry the same request ID to finish its receipt; do not clear.',
                                _code='publication_interrupted')
                try:
                    os.unlink(recovery_path(root, path))
                except OSError:
                    pass
                failures.append(dict(path=directory, error=type(exc).__name__))
        return dict(outcome='blocked', errors=failures, action='Keep this session and the draft. Both supported locations failed; report access/storage failure. Do not clear or claim the handoff was saved.')



def note(path, root, session, text):
    """Append a sealed fact to a published checkpoint's notes sidecar; never edits the checkpoint."""
    root = handoff_identity.project_root(root)
    target = os.path.realpath(os.path.expanduser(path)) if os.path.isfile(os.path.expanduser(path)) else ledger.resolve(path, root)['authoritative']
    if not target or not os.path.isfile(target):
        return dict(outcome='none', action='No saved handoff matches %r; note needs a published checkpoint path or topic.' % str(path)[:200])
    checkpoint = Record.load(target)
    if not checkpoint.trusted():
        return dict(outcome='blocked', path=target, action='Checkpoint is not sealed by this machine (unpublished, edited or foreign); notes attach only to trusted checkpoints.')
    if checkpoint.fm.get('status') in ('superseded', 'abandoned', 'unpublished'):
        return dict(outcome='closed', path=target, action='Checkpoint is %s; record the fact in its successor or a new save.' % checkpoint.fm.get('status'))
    added = handoff_notes.add(target, checkpoint.fm['checkpoint_id'], text, session, terminal_id(), ledger.locked)
    if added['outcome'] == 'closed':
        return dict(outcome='closed', path=target, successor=added['successor'],
                    action='Notes on this checkpoint are closed; its successor %s carries them. Note that checkpoint instead.' % added['successor'])
    return dict(outcome='noted', path=target, seq=added['seq'], notes=added['notes'],
                action='Note sealed in the checkpoint sidecar; resume delivers it after the body. Never edit .handoffs/*.md.')


def run_register(root, session, cmd, log, cwd, pid=None, command_id=None, rc_file=None):
    """Register a long-running process so a handoff carries it; the kit only observes it."""
    root = handoff_identity.project_root(root)
    try:
        out = handoff_runs.register(root, cmd, log, cwd, session, terminal_id(), pid=pid,
                                    command_id=command_id, rc_file=rc_file)
    except ValueError as exc:
        return dict(outcome='invalid', action=str(exc)[:500])
    return dict(outcome='registered', **out,
                action='Run registered: saves carry it, resume shows its live state, and a restart holds while it runs. '
                       'Release it with run-abandon %s --reason TEXT; the kit never kills it.' % out['run_id'])


def run_abandon(root, run_id, reason, session):
    """Release a run so it stops holding restarts; the process itself is untouched."""
    root = handoff_identity.project_root(root)
    try:
        view = handoff_runs.abandon(root, run_id, reason, session, terminal_id())
    except handoff_runs.NotOwner as exc:
        return dict(outcome='conflict', reason='not-owner', action=str(exc)[:500])
    except ValueError as exc:
        return dict(outcome='invalid', action=str(exc)[:500])
    return dict(outcome='abandoned', run=view,
                action='Run released; it no longer holds a restart. The process was not signalled.')


def run_list(root, session):
    root = handoff_identity.project_root(root)
    views = handoff_runs.for_session(root, session, terminal_id())
    result = dict(outcome='listed', runs=views)
    bad = handoff_runs.problems(root)
    if bad:
        result['problems'] = bad
    return result


def merged_runs(root, fm):
    """Live registry views for the checkpoint's session; the frontmatter snapshot fills in runs the
    registry lost (registry wins by run_id). Abandoned runs are not delivered."""
    live = {v['run_id']: v for v in handoff_runs.for_session(root, fm.get('session_id') or '')}
    for view in handoff_runs.from_snapshot(fm.get('runs')):
        live.setdefault(view['run_id'], view)
    return [v for v in sorted(live.values(), key=lambda v: (str(v.get('started_at') or ''), v['run_id']))
            if v['state'] != 'abandoned']


PACKAGE_BYTES = 32_000


def read_text(path):
    with open(path, 'rb') as f:
        return f.read().decode('utf-8')


def snapshot(path):
    return ledger.content_fingerprint(read_text(path))


def recover_transfer(path, root, session, previous_session, resumed_at, fingerprint, confirm=False):
    root, path = handoff_identity.project_root(root), os.path.realpath(path)
    if not confirm:
        return dict(outcome='needs-confirmation', path=path,
                    action='Ask the user to confirm that this terminal actually performed the legacy transfer, using its transcript and exact holder/time. Only then rerun with --confirm-holder. The saver terminal is not evidence.')
    if not terminal_id():
        raise ValueError('Legacy recovery requires the current stable terminal identity.')
    with ledger.locked(handoff_identity.publisher_lock_path(root)), ledger.locked(path):
        fm = Record.load(path).fm
        ledger._check_owner(path, session)
        if (ledger.resolve(path, root)['authoritative'] != path or fm.get('status') != 'resumed'
                or fm.get('resumed_by') != previous_session or fm.get('resumed') != resumed_at
                or snapshot(path) != fingerprint):
            raise ValueError('Legacy holder/time changed or checkpoint is no longer authoritative; inspect history.')
        holder = resumed_holder(root, path, fm)
        if (holder.get('provenance') == 'user-attested-legacy-holder'
                and holder.get('terminal') == terminal_id()):
            return dict(outcome='recovered', path=path, action='This exact legacy transfer was already recovered for this terminal. Retry the preserved continuation draft.')
        if holder.get('terminal') or holder.get('runner_id'):
            raise ValueError('This transfer already has holder provenance; continue in its holding terminal.')
        receipt = dict(path=path, fingerprint=snapshot(path), acknowledged_at=resumed_at,
                       verified=True, terminal=terminal_id(), runner_id='', dependencies={},
                       provenance='user-attested-legacy-holder', recovered_by=session,
                       recovered_at=datetime.now().isoformat(timespec='microseconds'))
        write_receipt(root, previous_session, path, receipt)
        return dict(outcome='recovered', path=path,
                    action='Recorded the user-attested legacy holder without changing lineage. Retry the preserved continuation draft with save; do not execute historical next steps again.')


INTENT_TTL = 30 * 86400


def prune_publication_intents(root):
    from pathlib import Path
    with ledger.locked(handoff_identity.publisher_lock_path(root)):
        directory = Path(os.path.expanduser('~/.local/state/session-handoff/publications'))
        for item in directory.glob('*.json'):
            try:
                intent = load_state_json(str(item))
                if (os.path.realpath(intent.get('root', '')) == os.path.realpath(root)
                        and time.time() - float(intent.get('created_at', 0)) > INTENT_TTL):
                    item.unlink()
            except (OSError, ValueError, TypeError):
                pass

def recovery_path(root, path):
    key = hashlib.sha256((os.path.realpath(handoff_identity.project_root(root)) + '\0' + os.path.realpath(path)).encode()).hexdigest()
    return os.path.expanduser('~/.local/state/session-handoff/publications/' + key + '.json')


def repair(path, root, session):
    root, path = handoff_identity.project_root(root), os.path.realpath(path)
    if not os.path.exists(path):
        return dict(outcome='none', path=path, action='No checkpoint exists at this path; nothing to repair. Use lookup to find the intended checkpoint. If a save was interrupted before the document was written, retry the original save request ID and draft.')
    with ledger.locked(handoff_identity.publisher_lock_path(root)), ledger.locked(path):
        try:
            recovery = load_state_json(recovery_path(root, path))
        except FileNotFoundError:
            recovery = publication_recovery(root, path)
            return dict(outcome='needs-original-draft', path=path, recovery=recovery, action=recovery['text'])
        key = hashlib.sha256((os.path.realpath(root) + '\0' + path).encode()).hexdigest()
        text = read_text(path)
        if not ledger.valid_seal(recovery['seal'], key, hashlib.sha256(text.encode()).hexdigest()):
            raise ValueError('Publication recovery intent is not authenticated; keep the checkpoint and original draft.')
        checkpoint = Record(path, text)
        fm = checkpoint.fm
        if (recovery['path'] != path or os.path.realpath(recovery['root']) != os.path.realpath(root)
                or not checkpoint.open_strict):
            raise ValueError('Checkpoint changed since publication intent; preserve it and reconcile before repair.')
        if fm.get('terminal'):
            owned = terminal_id() == fm['terminal']
        else:
            owned = session == fm.get('session_id')
        if not owned:
            raise ValueError('Repair belongs to another terminal/session; run it in the publishing terminal.')
        ledger._check_owner(path, session)
        if ledger.resolve(path, root)['authoritative'] != path:
            raise ValueError('Checkpoint is no longer authoritative; inspect history before repair.')
        write_json(path + '.published', ledger.seal(fm['checkpoint_id'], ledger.content_fingerprint(text)))
        return dict(outcome='saved', path=path, checkpoint_id=fm['checkpoint_id'],
                    action='Publication repaired. Run lookup and follow the current continuation policy; do not restart from stale instructions.')


def receipt_path(root, session, path=None):
    if path is None:
        return handoff_identity.prepared_receipt_path(root, session)
    key = hashlib.sha256((os.path.realpath(handoff_identity.project_root(root)) + '\0' + session + '\0'
                          + os.path.realpath(path)).encode()).hexdigest()
    return os.path.expanduser('~/.local/state/session-handoff/transfers/' + key + '.json')


def transfer_seal_fields(root, session, path, receipt):
    identity = hashlib.sha256((os.path.realpath(handoff_identity.project_root(root)) + '\0' + session
                               + '\0' + os.path.realpath(path)).encode()).hexdigest()
    payload = {k: v for k, v in receipt.items() if k != 'seal'}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return identity, fingerprint


def valid_transfer_receipt(root, session, path, receipt):
    if not isinstance(receipt, dict):
        return False
    try:
        identity, fingerprint = transfer_seal_fields(root, session, path, receipt)
        return ledger.valid_seal(receipt.get('seal'), identity, fingerprint)
    except (RecursionError, ValueError, TypeError):
        return False


def write_receipt(root, session, path, receipt):
    receipt.update(session_id=session, project=os.path.realpath(handoff_identity.project_root(root)))
    identity, fingerprint = transfer_seal_fields(root, session, path, receipt)
    receipt['seal'] = ledger.seal(identity, fingerprint)
    write_json(receipt_path(root, session, path), receipt)


def read_receipt(root, session, path):
    try:
        return load_state_json(receipt_path(root, session, path))
    except FileNotFoundError:
        # Existing same-session receipts remain usable; never invent provenance.
        return load_state_json(receipt_path(root, session))


def write_json(path, value):
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.state-', dir=directory)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(value, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def reference(root, spec):
    import re
    match = re.fullmatch(r'(.+)#L([1-9][0-9]*)-L([1-9][0-9]*)', spec)
    name = match[1] if match else spec
    path = os.path.realpath(os.path.join(root, os.path.expanduser(name)))
    if not match:
        return path, read_text(path)
    first, last = int(match[2]), int(match[3])
    if last < first:
        raise ValueError('Invalid reference line range: ' + spec)
    parts = []
    with open(path, 'rb') as f:
        for count in range(1, last + 1):
            line = f.readline()
            if not line:
                raise ValueError('Reference line range extends past EOF: ' + spec)
            if count >= first:
                parts.append(line)
    return path + '#L%d-L%d' % (first, last), b''.join(parts).decode('utf-8')


def _inside(real_root, spec, root):
    name = re.sub(r'#L[0-9]+-L[0-9]+$', '', spec)
    target = os.path.realpath(os.path.join(root, os.path.expanduser(name)))
    return target == real_root or target.startswith(real_root + os.sep)


def skill_roots():
    """Installed skill roots in precedence order; the first root providing a name wins."""
    roots = [r for r in os.environ.get('HANDOFF_SKILL_ROOTS', '').split(os.pathsep) if r]
    codex = os.environ.get('CODEX_HOME') or '~/.codex'
    return [os.path.expanduser(r) for r in roots + ['~/.agents/skills', '~/.claude/skills', os.path.join(codex, 'skills')]]


def installed_catalog():
    skills = {}
    for root in skill_roots():
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            path = os.path.join(root, name, 'SKILL.md')
            if name not in skills and os.path.isfile(path):
                skills[name] = path
    return dict(skills=skills, loaded=[])


def _retired_action(path):
    """Refusal text for an auto-closed (#162) checkpoint, naming the sealed evidence."""
    fm = Record.load(path).fm
    retired = handoff_notes.read(path, fm.get('checkpoint_id', ''))['retired'] or {}
    ticket = (retired.get('evidence') or {}).get('ticket') or 'unknown'
    return ('Retired: ticket %s is done and its commits are on origin/main (sidecar evidence). '
            'If work remains, save a new checkpoint.' % ticket)


def with_identity(result, fm):
    """Deliver the checkpoint's work metadata as `identity` and lead the action with
    the role: a resumed session otherwise loses who it was working as (#13).
    A legacy checkpoint without the lines delivers no identity and an unchanged action."""
    identity = {k: v for k, v in checkpoint_metadata(fm).items() if k in ('role', 'ticket', 'base')}
    if not identity:
        return result
    result['identity'] = identity
    if identity.get('role'):
        lead = 'You are working as %s' % identity['role']
        if identity.get('ticket'):
            lead += ' on ticket %s' % identity['ticket']
        result['action'] = lead + '. ' + result.get('action', '')
    return result


def prepare(path, root, session, execute=False, catalog=None, budget=PACKAGE_BYTES, reuse_receipt=None, exact=False):
    import time
    root = handoff_identity.project_root(root)
    selection = dict(requested_path=str(path), redirected=False)
    errors = []
    ledger._records(root, errors)
    if errors:
        return dict(**selection, outcome='blocked', errors=errors[:5], action='Restore read access before preparing; authoritative state may be hidden.')
    requested = path
    resolved = ledger.resolve(path, root)
    path = resolved['authoritative']
    if not path:
        return dict(**selection, outcome='none', action='No saved handoff matches the requested target %r. Use lookup only to select different saved work explicitly; native conversation recovery is independent.' % str(requested)[:200])
    redirected = os.path.isfile(requested) and os.path.realpath(requested) != os.path.realpath(path)
    selection.update(path=path, redirected=redirected)
    status = resolved['chain'][-1]['status']
    if status == 'retired':
        return dict(**selection, outcome='closed', action=_retired_action(path))
    if status not in ('open', 'unpublished'):
        return dict(**selection, outcome='closed', action='This topic is already transferred or closed. Use history for inspection; do not adopt it.')
    if exact and redirected:
        return dict(**selection, outcome='redirected', action='The requested checkpoint resolves to a different authoritative checkpoint. Inspect that path or omit --exact to follow it.')
    if status == 'unpublished':
        recovery = publication_recovery(root, path)
        return dict(**selection, outcome='incomplete', recovery=recovery, action=recovery['text'])
    supplied = catalog is not None
    catalog = catalog if supplied else installed_catalog()
    if not isinstance(catalog, dict) or not isinstance(catalog.get('skills', {}), dict) or not isinstance(catalog.get('loaded', []), list):
        raise ValueError('Catalog must contain a skills mapping and a loaded-path list.')
    if not all(isinstance(x, str) for x in list(catalog.get('skills', {}).values()) + catalog.get('loaded', [])):
        raise ValueError('Installed skill paths must be strings.')
    try:
        fingerprint = snapshot(path)
        text = read_text(path)
        checkpoint = Record(path, text)
        fm = checkpoint.fm
        problems = ledger._problems(text, fm)
        if problems or not fm:
            raise ValueError('Repair the checkpoint before preparation: ' + '; '.join(problems))
        ledger._check_owner(path, session)
        body = text.split('\n---\n', 1)[-1]
        notes_state = handoff_notes.read(path, fm.get('checkpoint_id', ''))
        notes_section, notes_omitted = handoff_notes.render(notes_state['notes'])
        body += notes_section
        run_views = merged_runs(root, fm)
        body += handoff_runs.render(run_views)
        refs, skills, all_skills, seen, dependencies = [], [], [], set(), {}
        required = ledger._split_csv(fm.get('references', ''))
        own = checkpoint.trusted()
        real_root = os.path.realpath(root)
        withheld = []
        for spec in required:
            if not own and not _inside(real_root, spec, root):
                withheld.append(spec)  # untrusted checkpoints cannot pull files from outside the project
                continue
            canonical, content = reference(root, spec)
            if canonical in seen:
                continue
            seen.add(canonical)
            dependencies[canonical] = hashlib.sha256(content.encode()).hexdigest()
            refs.append(dict(path=canonical, text=content))
        # A server-stored receipt plus possession of its opaque token binds reuse
        # to a previous delivery, this session, and unchanged content.
        reference_fingerprints = dict(dependencies)
        notes_digest = handoff_notes.digest(notes_state)  # new notes defeat reuse
        if run_views:  # a run changing state defeats reuse too; no runs keeps the legacy digest
            notes_digest = hashlib.sha256((notes_digest + '\0' + json.dumps(
                [[v['run_id'], v['state'], v['rc'], v['log_missing']] for v in run_views])).encode()).hexdigest()
        delivery_file = handoff_identity.delivery_receipt_path(root, session)
        reused_bytes = 0
        if reuse_receipt:
            try:
                delivered = load_state_json(delivery_file)
                if (delivered['token'] == reuse_receipt and delivered['path'] == path
                        and delivered['fingerprint'] == fingerprint
                        and delivered['references'] == reference_fingerprints
                        and delivered.get('notes', handoff_notes.digest(dict(notes=[], closed=None))) == notes_digest
                        and 0 <= time.time() - delivered['created'] < 7200):
                    reused_bytes = len(body.encode()) + sum(len(r['text'].encode()) for r in refs)
            except (OSError, ValueError, KeyError, TypeError):
                pass  # Missing, expired or changed delivery safely reloads in full.
        loaded = {os.path.realpath(p) for p in catalog.get('loaded', [])}
        # Include this workflow's loaded instructions in the context-size estimate.
        policy_path = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', 'SKILL.md'))
        policy_bytes = len(read_text(policy_path).encode())
        if execute:
            policy_bytes += len(read_text(os.path.join(os.path.dirname(policy_path), 'continuation.md')).encode())
        loaded.add(policy_path)
        omitted_skills = 0
        if execute:
            names = ledger._split_csv(fm.get('skills', ''))
            for name in names:
                source = catalog.get('skills', {}).get(name)
                if not source:
                    raise ValueError('Required skill unavailable in the %s installed catalog: %s' % ('supplied' if supplied else 'scanned (' + os.pathsep.join(skill_roots()) + ')', name))
                canonical = os.path.realpath(source)
                if canonical in seen:
                    omitted_skills += 1
                    continue
                seen.add(canonical)
                content = read_text(canonical)
                dependencies[canonical] = hashlib.sha256(content.encode()).hexdigest()
                all_skills.append(dict(name=name, text=content))
                if canonical in loaded:
                    omitted_skills += 1
                    continue
                skills.append(dict(name=name, path=canonical, text=content))
        result = dict(**selection, outcome='prepared' if execute else 'retrieved', body=body,
                      references=refs, skills=skills,
                      action=('Run verify if requested, reconcile reported workspace changes, then acknowledge before executing next steps.' if execute else
                              'Report the objective and next step. Retrieval is complete; do not claim, verify, load execution skills or execute next steps without authorization.'),
                      verify_required=bool(fm.get('verify')) if execute else False,
                      trusted=own,
                      workspace=ledger.claim_report(path) if execute else [],
                      optional_references=ledger._split_csv(fm.get('optional_references', ''))[:8])
        result['review'] = read_review(path)
        result['reviewed'] = result['review']['reviewed']
        with_identity(result, fm)
        if fm.get('continuity'):
            result['continuity'] = continuity_items(json.loads(fm['continuity']))
        if fm.get('predecessor'):
            result['predecessor'] = fm['predecessor']
        if notes_state['notes']:
            result['notes'] = len(notes_state['notes'])
        if run_views:
            result['runs'] = len(run_views)
            if any(v['state'] == 'running' for v in run_views):
                result['action'] += (' A registered process is still running: read its log under Registered processes; '
                                     'do not rerun or kill it.')
        if notes_omitted:
            result['notes_omitted'] = notes_omitted
        if notes_state['problems']:
            result['note_problems'] = notes_state['problems']
            result['action'] += ' %d checkpoint note line(s) failed their seal and were not delivered.' % notes_state['problems']
        if withheld:
            result['withheld_references'] = withheld
            result['action'] += ' References outside the project root were not loaded (untrusted checkpoint): ' + ', '.join(withheld[:8])
        import uuid
        delivery_token = uuid.uuid4().hex
        result['delivery_receipt'] = delivery_token
        if reused_bytes:
            del result['body']
            result['references'] = []
            result['reused_from'] = reuse_receipt
        # JSON overhead counts too. Loaded skills still consume context even though not re-emitted.
        existing_bytes = sum(len(read_text(p).encode()) for p in (loaded & seen) - {policy_path})
        result['metrics'] = dict(body_bytes=len(body.encode()), reference_bytes=sum(len(r['text'].encode()) for r in refs),
                                 skill_bytes=sum(len(s['text'].encode()) for s in skills),
                                 already_loaded_bytes=existing_bytes, reused_bytes=reused_bytes, deduplicated_skills=omitted_skills,
                                 token_estimate_method='UTF-8 bytes / 4; estimate, not tokenizer measurement', budget_bytes=budget)
        result['metrics']['workflow_bytes'] = policy_bytes
        size = len(json.dumps(result, ensure_ascii=False).encode()) + existing_bytes + reused_bytes + policy_bytes + 128
        result['metrics'].update(package_bytes=size, estimated_tokens=(size + 3) // 4)
        if size > budget:
            result['warnings'] = ['Complete resume package exceeds the recommended %d bytes; consider a smaller core or narrower references.' % budget]
        if execute:
            with ledger.locked(path):
                ledger._check_owner(path, session)
                if snapshot(path) != fingerprint:
                    raise ValueError('Checkpoint changed during preparation; retry prepare.')
                ledger._set_fields(path, [('claimed', datetime.now().strftime(ledger.STAMP)), ('claim_owner', session)], ('claimed:', 'claim_owner:'))
                try:
                    write_receipt(root, session, path, dict(path=path, fingerprint=fingerprint, dependencies=dependencies,
                               prepared_at=time.time(), verified=not bool(fm.get('verify')), metrics=result['metrics'],
                               terminal=terminal_id(), runner_id=os.environ.get('HANDOFF_RUN_ID', ''),
                               package=dict(body=body, references=refs, skills=all_skills)))
                except OSError:
                    ledger._set_fields(path, [], ('claimed:', 'claim_owner:'))
                    raise
        # Cache delivery metadata only; retrieval never mutates checkpoint state.
        # Failure to cache cannot invalidate an otherwise successful preparation.
        try:
            write_json(delivery_file, dict(token=delivery_token, path=path, fingerprint=fingerprint,
                       references=reference_fingerprints, notes=notes_digest, created=time.time()))
        except OSError:
            result.pop('delivery_receipt', None)
        return result
    except (OSError, ValueError) as exc:
        return dict(**selection, outcome='needs-context', action=str(exc)[:700] + ' Preserve the checkpoint. Resolve the named dependency; do not acknowledge or search unrelated history.')


def prepared_receipt(path, root, session):
    import time
    receipt = read_receipt(root, session, path)
    if not valid_transfer_receipt(root, session, path, receipt):
        raise ValueError('Preparation receipt is unsigned or invalid; run prepare --execute again.')
    if receipt.get('seal') and receipt.get('terminal') and receipt['terminal'] != terminal_id():
        raise ValueError('Preparation belongs to a different terminal; do not acknowledge it.')
    if os.path.realpath(receipt['path']) != os.path.realpath(path) or time.time() - receipt['prepared_at'] > 7200:
        raise ValueError('Preparation absent or expired; prepare again.')
    resolved = ledger.resolve(path, root)
    if not resolved['chain'] or resolved['chain'][-1]['status'] != 'open' or os.path.realpath(resolved['authoritative']) != os.path.realpath(path):
        raise ValueError('Checkpoint is no longer authoritative open work; refresh lookup.')
    ledger._check_owner(path, session)
    checkpoint = Record.load(path)
    if checkpoint.claim_owner != session or not ledger._claimed_recently(checkpoint.fm, datetime.now()):
        raise ValueError('Preparation no longer holds a live claim; prepare again.')
    if snapshot(path) != receipt['fingerprint']:
        raise ValueError('Checkpoint changed after preparation; prepare again.')
    for spec, expected in receipt['dependencies'].items():
        _, content = reference(root, spec)
        if hashlib.sha256(content.encode()).hexdigest() != expected:
            raise ValueError('Required dependency changed; prepare again: ' + spec)
    return receipt


def record_resume_note(root, session, fm):
    """Persist the transfer's original clock in the observed successor's note.

    Transfer ownership is checked by the caller. Replays retain the sealed
    acknowledgement timestamp rather than restarting the rapid-resume clock.
    """
    import time
    try:
        resumed_at = datetime.fromisoformat(fm['resumed']).timestamp()
        note = ledger.read_session_note(root, session=session)
        note.update(session_id=session, ts=time.time(), resumed_at=resumed_at, resumed_topic=fm.get('topic'))
        write_json(handoff_identity.session_note_path(root, session), note)
    except (OSError, ValueError, KeyError):
        pass  # Transfer succeeded; optional diagnostics must not fail resume.


def acknowledge(path, root, session):
    root = handoff_identity.project_root(root)
    if not os.path.exists(path):
        raise FileNotFoundError(errno.ENOENT, 'No such file or directory', path)  # before locked(): no stray .lock
    with ledger.locked(path):
        fm = Record.load(path).fm
        ledger._check_owner(path, session)
        if fm.get('status') == 'resumed' and fm.get('resumed_by') == session:
            if not owns_transfer(root, path, fm, session):
                raise ValueError('Transfer belongs to a different terminal; do not acknowledge it.')
            return dict(outcome='resumed', path=path, action='This session already acknowledged the transfer.')
        receipt = prepared_receipt(path, root, session)
        if not receipt['verified']:
            return dict(outcome='blocked', action='Verification has not passed. Run verify; keep the claim recoverable until preparation succeeds.')
        resumed_at = datetime.now().isoformat(timespec='microseconds')
        receipt.update(acknowledged_at=resumed_at, terminal=terminal_id(), runner_id=os.environ.get('HANDOFF_RUN_ID', ''))
        write_receipt(root, session, path, receipt)
        ledger._set_fields(path, [('status', 'resumed'), ('resumed', resumed_at), ('resumed_by', session),
                                  ('transfer_receipt', 'signed')],
                           ('status:', 'resumed:', 'resumed_by:', 'transfer_receipt:', 'claimed:', 'claim_owner:'))
        record_resume_note(root, session, dict(fm, resumed=resumed_at))
    return dict(outcome='resumed', path=path, action='Transfer acknowledged. Continue the authorized next step.')


def needs_confirmation(path, command):
    return dict(outcome='needs-confirmation', stage='verify', path=path, verify=command[:500],
                action='This checkpoint was not saved by this machine, so its verify command was not run. Show the user the command and ask whether to run it. If they approve, rerun with --confirm-verify. To read it without running anything: prepare <path> (retrieval).')


def verify(path, root, session, timeout=60, confirm=False):
    import subprocess
    import signal
    root = handoff_identity.project_root(root)
    receipt = prepared_receipt(path, root, session)
    checkpoint = Record.load(path)
    command, baseline = checkpoint.verify, ledger._split_csv(checkpoint.get('verify_baseline', ''))
    if not command:
        return dict(outcome='verified', exit_code=0, action='No recorded verification command; no speculative suite is required.')
    if not confirm and not checkpoint.trusted():
        return needs_confirmation(path, command)
    log_dir = os.path.join(os.path.dirname(path), '.verification')
    os.makedirs(log_dir, exist_ok=True)
    fd, log = tempfile.mkstemp(prefix='verify-', suffix='.log', dir=log_dir)
    timed_out = False
    # Bash pipefail preserves failure from any pipeline stage; no output flows into the prompt live.
    with os.fdopen(fd, 'wb') as output:
        process = subprocess.Popen(['bash', '-o', 'pipefail', '-c', command], cwd=root,
                                   stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=max(0.05, min(timeout, 3600)))
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            code = process.wait()
    outcome = 'verification-timeout' if timed_out else 'verified' if code == 0 else 'verification-failed'
    failures = failed_tests(log) if code and not timed_out and baseline else []
    # A baseline match is trusted only when pytest finished its summary and reported no ERROR lines.
    known = bool(failures) and set(failures) == set(baseline) and clean_pytest_summary(log)
    # Recheck content and ownership after the command; never bless a changed checkpoint.
    receipt = prepared_receipt(path, root, session)
    receipt['verified'] = (code == 0 or known) and not timed_out
    write_receipt(root, session, path, receipt)
    excerpt = ''
    if code or timed_out:
        with open(log, 'rb') as f:
            f.seek(max(0, os.path.getsize(log) - 2000))
            excerpt = f.read(2000).decode('utf-8', errors='replace')
    result = dict(outcome=outcome, exit_code=code, log=log, excerpt=excerpt,
                  action='Acknowledge the transfer.' if receipt['verified'] else 'Inspect the bounded failure excerpt or log; fix and retry, or release the claim. The handoff remains recoverable.')
    if known:
        result.update(outcome='verified', excerpt='', baseline_failures=failures,
                      action='These failures were already recorded at save time (verify_baseline); nothing regressed. Acknowledge the transfer.')
    elif failures:
        result.update(new_failures=[f for f in failures if f not in baseline],
                      fixed=[b for b in baseline if b not in failures])
    return result


def failed_tests(log, limit=200):
    """Pytest node ids from 'FAILED <id> - <reason>' summary lines, in order, deduplicated."""
    found = {}
    with open(log, 'rb') as f:
        for raw in f:
            line = raw.decode('utf-8', errors='replace').rstrip('\r\n')
            if line.startswith('FAILED ') and len(found) < limit:
                found.setdefault(line[7:].split(' - ', 1)[0].strip(), None)
    return [f for f in found if f]


def clean_pytest_summary(log):
    """True when the log ends a pytest run ('... in 1.2s') and has no 'ERROR <id>' summary lines."""
    import re
    done = errors = False
    with open(log, 'rb') as f:
        for raw in f:
            line = raw.decode('utf-8', errors='replace').rstrip('\r\n')
            errors = errors or line.startswith('ERROR ')
            done = done or bool(re.search(r'\bin \d+(\.\d+)?s\b', line) and re.search(r'\b(failed|passed|error)', line))
    return done and not errors


def section(body, title):
    import re
    match = re.search(r'^## %s(?:[ \t][^\n]*)?$\n(.*?)(?=^## |\Z)' % re.escape(title), body, re.M | re.S)
    return match[1].strip() if match else ''


def report_back_draft(root, session, path):
    """Write a local draft only. Caller holds the checkpoint lock after preparation.

    No transport or recipient discovery: missing addresses remain unspecified.
    A retry never overwrites a draft the successor may have edited.
    """
    from handoff_contract import checkpoint_metadata
    checkpoint = Record.load(path)
    body = checkpoint.text.split('\n---\n', 1)[-1]
    requester = section(body, 'Requester') or None
    ticket = checkpoint_metadata(checkpoint.fm).get('ticket')
    if requester is None and ticket is None:
        return dict(outcome='skipped')
    transfer = receipt_path(root, session, path)
    draft_path = os.path.join(os.path.dirname(transfer), 'drafts',
                              os.path.basename(transfer) + '.report-back.json')
    if not os.path.exists(draft_path):
        message = ('Report-back draft — not sent. Confirm recipient and facts before sending.\n'
                   'Requester: %s\nTicket: %s\nCheckpoint: %s\n\n'
                   'Resuming: %s\n\nSaved state (not a live status check):\n%s\n\n'
                   'Planned next steps (not yet executed):\n%s\n') % (
                       requester or '[unspecified]', ticket or '[unspecified]', path,
                       section(body, 'Objective'), section(body, 'Current state'), section(body, 'Next steps'))
        write_json(draft_path, dict(status='draft', sent=False, requester=requester,
                                   ticket=ticket, checkpoint=path, message=message))
    return dict(outcome='drafted', path=draft_path, status='draft')


REPLAY_TTL = 7200
NEXT_STEP_BYTES = 3000
NEXT_STEP_MARKER = ' [... continues in the body under ## Next steps]'


def next_step_lead(steps, limit=NEXT_STEP_BYTES):
    """Next steps, cut so the JSON-encoded copy fits limit bytes, marked when cut."""
    def size(text):
        return len(json.dumps(text, ensure_ascii=False).encode())
    if size(steps) <= limit:
        return steps
    low, high = 0, len(steps)
    while low < high:  # longest prefix whose encoded form, plus the marker, fits
        middle = (low + high + 1) // 2
        if size(steps[:middle] + NEXT_STEP_MARKER) <= limit:
            low = middle
        else:
            high = middle - 1
    return steps[:low] + NEXT_STEP_MARKER


def replay_fresh(receipt):
    import time
    return 0 <= time.time() - float(receipt.get('prepared_at', 0)) <= REPLAY_TTL


def prune_transfer_payloads(root):
    from pathlib import Path
    directory = Path(os.path.expanduser('~/.local/state/session-handoff/transfers'))
    for item in directory.glob('*.json'):
        try:
            receipt = load_state_json(str(item))
            if (receipt.get('project') != os.path.realpath(root) or replay_fresh(receipt)
                    or not (receipt.get('delivery') or receipt.get('package'))):
                continue
            path, session = receipt['path'], receipt['session_id']
            if not valid_transfer_receipt(root, session, path, receipt):
                continue  # Untrusted metadata cannot choose a filesystem lock target.
            with ledger.locked(path):
                receipt = read_receipt(root, session, path)
                if valid_transfer_receipt(root, session, path, receipt) and not replay_fresh(receipt):
                    receipt.pop('delivery', None)
                    receipt.pop('package', None)
                    receipt['delivery_state'] = 'expired'
                    write_receipt(root, session, path, receipt)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Cache pruning never blocks current work.


def pending_delivery(root, path, fm, session):
    # Most records were flushed long ago: inspect small metadata before hashing
    # checkpoint content or resolving its lineage in the bounded hook worker.
    if fm.get('status') != 'resumed':
        return False
    try:
        receipt = read_receipt(root, fm.get('resumed_by', ''), path)
        if receipt.get('delivery_state') != 'pending' or not replay_fresh(receipt):
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return (owns_transfer(root, path, fm, session)
            and ledger.resolve(path, root)['authoritative'] == path)


def delivered(root, path, session):
    # A successful flush is transport evidence only, not proof the host consumed
    # the response. Explicit holder replay remains available afterward.
    with ledger.locked(path):
        fm = Record.load(path).fm
        if owns_transfer(root, path, fm, session):
            receipt = resumed_holder(root, path, fm)
            if receipt.get('delivery'):
                receipt['delivery_state'] = 'flushed'
                write_receipt(root, fm['resumed_by'], path, receipt)


def staleness_verdict(root, path):
    """The checkpoint's staleness verdict; never raises, so it can never fail a resume."""
    try:
        import handoff_mcp
        import handoff_staleness
        return handoff_staleness.classify(root, Record.load(path).fm, handoff_mcp.backlog_lookup(root))
    except Exception as exc:
        return dict(verdict='unclassified', source='none', reason='staleness check failed (%s)' % type(exc).__name__)


STALE_VERDICTS = ('progressed', 'superseded', 'conflicting')


def attach_staleness(root, result):
    """Add the verdict; a stale one also leads the action so a successor cannot miss it."""
    verdict = result['staleness'] = staleness_verdict(root, result['path'])
    if verdict.get('verdict') in STALE_VERDICTS:
        result['action'] = 'Staleness %s (%s): %s; reconcile before continuing. %s' % (
            verdict['verdict'], verdict.get('source', ''), verdict.get('reason', ''), result.get('action', ''))
    return result


def exact_resume_refusal(root, target):
    resolved = ledger.resolve(target, root)
    path = resolved.get('authoritative')
    if path and os.path.isfile(target) and os.path.realpath(target) != os.path.realpath(path):
        status = resolved['chain'][-1]['status']
        return dict(outcome='closed' if status not in ('open', 'unpublished') else 'redirected',
                    stage='selection', requested_path=str(target), path=path, redirected=True,
                    action='The exact checkpoint is no longer authoritative. Inspect the reported path and ask before selecting different work.')
    return None


def replay_transfer(root, session, target, exact=False):
    resolved = ledger.resolve(target, root)
    path = resolved.get('authoritative')
    if not path:
        return None
    with ledger.locked(path):
        if exact:
            refusal = exact_resume_refusal(root, target)
            if refusal:
                return refusal
        if ledger.resolve(path, root)['authoritative'] != path:
            return None  # A successor may have published while waiting for this lock.
        fm = Record.load(path).fm
        if fm.get('status') != 'resumed' or not owns_transfer(root, path, fm, session):
            return None
        ledger._check_owner(path, session)
        receipt = resumed_holder(root, path, fm)
        package = receipt.get('delivery')
        if not package or not replay_fresh(receipt):
            return None
        for spec, expected in receipt['dependencies'].items():
            try:
                _, content = reference(root, spec)
            except (OSError, ValueError) as exc:
                return dict(outcome='needs-context', path=path,
                            action='Replay dependency unavailable: ' + spec + ' (' + type(exc).__name__ + '); restore it or reconcile from history.')
            if hashlib.sha256(content.encode()).hexdigest() != expected:
                return dict(outcome='needs-context', path=path,
                            action='A replay dependency changed: ' + spec + '; inspect history and reconcile before continuing.')
        # Refresh workspace findings; replay never runs verification a second time.
        package['workspace'] = ledger.claim_report(path)
        package['review'] = read_review(path)
        package['reviewed'] = package['review']['reviewed']
        return package


def resume(root, session, target=None, budget=PACKAGE_BYTES, confirm_verify=False,
           catalog=None, reuse_receipt=None, legacy_next_step=False, exact=False):
    result = _resume(root, session, target, budget, confirm_verify, catalog, reuse_receipt, legacy_next_step, exact)
    if 'workspace' not in result and result.get('outcome') != 'none':
        # Every outcome owes the subagent report (G25), so a successor stopped
        # anywhere still knows which builders run and does not relaunch them.
        try:
            path = result.get('path') or ledger.resolve(target, root)['authoritative']
            if path:
                result['workspace'] = handoff_runs.subagent_report(Record.load(path).get('subagents', ''))
        except (OSError, ValueError, TypeError, KeyError, ledger.ConflictError):
            pass  # no readable checkpoint, so no recorded subagents to report
    return result


def _resume(root, session, target=None, budget=PACKAGE_BYTES, confirm_verify=False,
            catalog=None, reuse_receipt=None, legacy_next_step=False, exact=False):
    """Select, prepare --execute, verify and acknowledge in one call; stop at the first failing stage."""
    root = handoff_identity.project_root(root)
    prune_transfer_payloads(root)
    prune_publication_intents(root)
    errors = []
    records = ledger._records(root, errors)
    if errors:
        return dict(outcome='blocked', errors=errors[:5],
                    action='Restore read access before resume or replay; newer authoritative work may be hidden.')
    if target is None:
        pending = []
        for record in records:
            if pending_delivery(root, record['path'], record['fm'], session):
                pending.append(record['path'])
        current_open = [r['path'] for r in records if r['record'].is_open
                        and ((terminal_id() and r['fm'].get('terminal') == terminal_id())
                             or r['fm'].get('session_id') == session)]
        if pending and current_open:
            return dict(outcome='choose', candidates=[dict(path=p) for p in pending + current_open],
                        action='Select pending delivery or current open work explicitly, or none.')
        if len(pending) == 1:
            target = pending[0]
        elif pending:
            return dict(outcome='choose', candidates=[dict(path=p) for p in pending],
                        action='Select a pending delivery path to replay, or none.')
    if target is None:
        found = lookup(root, session=session)
        if found['outcome'] != 'available':
            return found
        target = found.get('selected')
        if not target:
            return dict(outcome='choose', total=found['total'], action='Rerun resume with one of these paths, or none.',
                        candidates=[dict(path=h['path'], topic=h['topic'], description=h['description'], mine=h['mine'])
                                    for h in found['items']])
    elif not ledger.resolve(target, root)['authoritative']:
        return dict(outcome='none', action='No handoff matches %r. Use lookup to inspect and explicitly select other saved work; native conversation recovery is independent.' % target[:200])
    if exact:
        refusal = exact_resume_refusal(root, target)
        if refusal:
            return refusal
    replay = replay_transfer(root, session, target, exact=exact)
    if replay:
        if replay.get('outcome') == 'resumed':
            attach_staleness(root, replay)  # outside the ledger lock: may hit the network
        return replay
    if not confirm_verify:
        # Untrusted verify commands are refused before any claim, so nothing is left to release.
        try:
            resolved = ledger.resolve(target, root)
            if resolved['chain'] and resolved['chain'][-1]['status'] == 'open':
                checkpoint = Record.load(resolved['authoritative'])
                command = checkpoint.verify
                if command and not checkpoint.trusted():
                    # Nothing is claimed yet, but the subagent report still applies (G25).
                    return dict(needs_confirmation(resolved['authoritative'], command),
                                workspace=handoff_runs.subagent_report(checkpoint.get('subagents', '')))
        except OSError:
            pass  # prepare reports unreadable state
    def stage(name, run, success):
        try:
            result = run()
        except (OSError, ledger.ConflictError, ValueError, TypeError, KeyError) as exc:
            result = dict(outcome='blocked', action=str(exc)[:500] + '; the handoff stays recoverable. Resolve this, then rerun resume.')
        return None if result['outcome'] in ((success,) if isinstance(success, str) else success) else dict(result, stage=name), result
    failed, prepared = stage('prepare', lambda: prepare(target, root, session, execute=True, budget=budget,
                                                       catalog=catalog, reuse_receipt=reuse_receipt, exact=exact), 'prepared')
    if failed:
        return failed
    path = prepared['path']
    verification = dict(outcome='not-required')
    if prepared['verify_required']:
        failed, checked = stage('verify', lambda: verify(path, root, session, confirm=confirm_verify), 'verified')
        if failed:
            # A resume that stops here still owes the subagent report (G25):
            # the successor must not relaunch builders that are still running.
            failed.setdefault('workspace', prepared['workspace'])
            return failed
        verification = {k: checked[k] for k in ('outcome', 'baseline_failures') if k in checked}
    body = prepared.get('body', '')
    result = dict(outcome='resumed', path=path, references=prepared['references'],
                  skills=[dict(name=s['name'], text=s['text']) for s in prepared['skills']],
                  next_step_section='Next steps', verification=verification,
                  workspace=prepared['workspace'], optional_references=prepared['optional_references'],
                  metrics=prepared['metrics'], action='Continue with ## Next steps in the delivered body.')
    for key in ('identity', 'continuity', 'predecessor', 'reviewed', 'review', 'notes', 'notes_omitted', 'note_problems', 'runs'):
        if key in prepared:
            result[key] = prepared[key]
    if 'note_problems' in prepared:
        result['action'] += ' %d checkpoint note line(s) failed their seal and were not delivered.' % prepared['note_problems']
    if 'body' in prepared:
        result['body'] = body
    else:
        result['reused_from'] = prepared['reused_from']
        result['action'] = 'Continue with ## Next steps in the body still in this session context.'
    with_identity(result, Record.load(path).fm)
    full = body or read_text(path).split('\n---\n', 1)[-1]
    steps = section(full, 'Next steps')
    # Always lead with a bounded copy right after action, so a clipped read keeps the next step
    result['next_step'] = steps if legacy_next_step else next_step_lead(steps)
    if 'withheld_references' in prepared:
        result['withheld_references'] = prepared['withheld_references']
    if 'warnings' in prepared:
        result['warnings'] = prepared['warnings']
    attach_staleness(root, result)
    # Persist the full package before acknowledging: stdout can fail after the
    # transfer. A retry by its holder replays without repeating verification.
    with ledger.locked(path):
        receipt = prepared_receipt(path, root, session)
        receipt['delivery_state'] = 'pending'
        if 'package' not in receipt:
            return dict(outcome='needs-context', stage='prepare', path=path, workspace=prepared['workspace'],
                        action='Legacy preparation has no complete replay package; run prepare --execute again before acknowledgement.')
        failed, draft = stage('report-back', lambda: report_back_draft(root, session, path), ('drafted', 'skipped'))
        if failed:
            failed.setdefault('workspace', prepared['workspace'])
            return failed
        if draft['outcome'] == 'drafted':
            result['report_back_draft'] = {k: draft[k] for k in ('path', 'status')}
        output_bytes = len(json.dumps(result, ensure_ascii=False).encode())
        if output_bytes > budget:
            result.setdefault('warnings', []).append(
                'Resume output exceeds the recommended %d bytes; all required content is included.' % budget)
        receipt['delivery'] = dict(result, **receipt['package'])
        receipt['delivery'].pop('reused_from', None)
        receipt['delivery']['action'] = 'Continue with ## Next steps in the delivered body.'
        with_identity(receipt['delivery'], Record.load(path).fm)
        receipt.pop('package', None)  # Keep one full payload after preparation becomes delivery.
        write_receipt(root, session, path, receipt)
    failed, _ = stage('acknowledge', lambda: acknowledge(path, root, session), 'resumed')
    if failed:
        failed.setdefault('workspace', prepared['workspace'])
    return failed or result


def wait(root, target, status, timeout=600, interval=2):
    """Poll until the newest handoff matching a topic or path reaches status (saved/open, or resumed)."""
    import time
    root = handoff_identity.project_root(root)
    deadline = time.monotonic() + max(0, timeout)
    real = os.path.realpath(os.path.expanduser(target))
    while True:
        matches = [r for r in ledger._records(root) if r['topic'] == target or os.path.realpath(r['path']) == real]
        if matches:
            newest = max(matches, key=lambda r: (r['ended'], r['path']))
            current = (newest['fm'].get('status') or 'open').lower()
            if current == ('resumed' if status == 'resumed' else 'open'):
                return dict(outcome='reached', path=newest['path'], status=status,
                            action=('Another session acknowledged this handoff; do not adopt it.' if status == 'resumed' else
                                    'The handoff is published and open; resume it with: resume ' + shlex.quote(newest['path'])))
        if time.monotonic() >= deadline:
            return dict(outcome='timeout', status=status, action='%r did not reach %s within %gs. Check the other session, then rerun wait with a longer --timeout.' % (target[:200], status, timeout))
        time.sleep(max(0.05, interval))


RETRIEVE_COMMANDS = frozenset(('retrieve', 'retrieve your handoff', 'retrieve handoff', 'show handoff', 'show the handoff'))
RESUME_COMMANDS = frozenset(('resume', 'resume handoff', 'resume the handoff', 'resume your handoff',
                             'continue the handoff', 'continue your handoff'))


def generic_intent(prompt):
    normalized = prompt.strip().lower().rstrip('.!')
    return 'retrieve' if normalized in RETRIEVE_COMMANDS else 'resume' if normalized in RESUME_COMMANDS else None


def checkpoint_times(item):
    """created / parked / last resumed, as shown to the user when choosing a checkpoint."""
    return 'created %s, parked %s, last resumed %s' % (
        (item.get('created') or item.get('ended') or '?')[:19], (item.get('parked') or '?')[:19],
        (item.get('last_resumed') or 'never')[:19])


def opening_action(prompt, result, session, auto=False, newest=False):
    """One authorization policy shared by startup and explicit opening commands."""
    import re
    normalized = prompt.strip().lower().rstrip('.!')
    intent = generic_intent(prompt)
    retrieve, resume = intent == 'retrieve', intent == 'resume'
    selected = None
    for item in result['items']:
        if normalized in ('resume ' + item['topic'].lower(), 'retrieve ' + item['topic'].lower()) or prompt.strip() in ('resume ' + item['path'], 'retrieve ' + item['path']):
            selected = item
            resume = normalized.startswith('resume ')
            retrieve = not resume
            break
    if prompt and not retrieve and not resume:
        return None
    if result['outcome'] != 'available':
        return result['action']
    items = result['items']
    if not prompt and not auto:
        return '%d open handoff(s) available. Continue the current request; retrieve or resume explicitly when relevant.' % result['total']
    # bd774633: just_parked answers a typed continue; a promptless autoresume start lists instead.
    if not selected and (result.get('selection') == 'newest_owned'
                         or result.get('selection') == 'just_parked' and prompt):
        selected = next((h for h in items if h['path'] == result['selected']), None)
    if not selected and result['total'] > 1 and not newest:
        return '%d open handoffs. Choose one (or none): ' % result['total'] + '; '.join('%d) %s (%s, %.0fd old): %s' % (i+1,h['topic'][:80],checkpoint_times(h),h['age_days'],h['description'][:180]) for i,h in enumerate(items)) + ('. and %d more; run lookup --offset 5' % (result['total']-5) if result['total']>5 else '') + ('. %d open handoff(s) older than 14 days; lookup --max-age-days 9999' % result['stale'] if result['stale'] else '') + '. Selection retrieves; explicit resume authorizes execution.'
    selected = selected or items[0]
    if not prompt and Record.load(selected['path']).paused:
        return ('Automatic handoff paused; checkpoint remains open at %s. Reduce re-entry context '
                'or wait for the restart budget, then explicitly ask to continue the handoff.' % selected['path'])
    if not session:
        return 'An open handoff is available. Supply a unique session identity to prepare; never borrow another session identity.'
    execute = resume or (auto and not retrieve)
    # With --session, `resume` is the one-shot command that claims, verifies and acknowledges.
    command = continuation_command(
        hooks_dir(), 'resume' if execute else 'prepare', selected['path'], session)
    suffix = ' It claims, verifies and acknowledges in one call; then continue with ## Next steps in its body.' if execute else ' Retrieve only; leave execution skills, verification and next steps until continuation is authorized.'
    notice = ledger.age_notice(selected)
    return "Handoff '%s' (%s, %.0fd old) — %s. " % (selected['topic'][:80],checkpoint_times(selected),selected['age_days'],selected['description'][:240]) + ('Note: %s. ' % notice if notice else '') + (('Fully automatic: this terminal\'s handoff; proceed without asking. ' if selected.get('terminal') else 'Fully automatic: newest of %d; proceed without asking. ' % result['total']) if newest else 'Proceed without asking. ' if auto and execute else '') + 'Run ' + command + '.' + suffix


def history(root, topic=None, offset=0, limit=10):
    records = ledger._records(handoff_identity.project_root(root))
    records = sorted((r for r in records if topic is None or r['topic'] == topic),
                     key=lambda r: (r['ended'], r['path']), reverse=True)
    limit = max(1, min(20, limit))
    offset = max(0, offset)
    items = [dict(path=r['path'], topic=r['topic'][:80], status=r['fm'].get('status', 'open')[:32],
                  description=r['fm'].get('description', '')[:240], created=r['ended'][:64])
             for r in records[offset:offset + limit]]
    return dict(outcome='history', items=items, total=len(records),
                next_offset=offset + limit if offset + limit < len(records) else None,
                action='History is inspection only. Closed records are not automatically adopted.')


def protocol_version():
    import re
    path = os.path.join(os.path.dirname(__file__), '..', 'SKILL.md')
    match = re.search(r'version:\s*"([^"\n]+)"', read_text(path))
    return match[1] if match else 'unknown'


def telemetry_report(path):
    """Bounded aggregate; legacy evidence is explicitly unclassified."""
    from collections import defaultdict
    groups = defaultdict(lambda: dict(count=0, package_bytes=0, reused_bytes=0))
    excluded = unknown = live = invalid = 0
    with open(path, 'rb') as f:
        size = os.fstat(f.fileno()).st_size
        truncated = size > 2_000_000
        if truncated:
            f.seek(-2_000_000, os.SEEK_END)
            f.readline()
        for line in f:
            try:
                r = decode_state_json(line)
                if not isinstance(r, dict):
                    raise ValueError('invalid record')
                sid = str(r.get('session_id') or '')
                if r.get('origin') == 'test' or sid.startswith('verify-') or sid == 'runner':
                    excluded += 1
                    continue
                if r.get('origin') != 'live':
                    unknown += 1
                    continue
                key = tuple(str(r.get(k, 'unknown'))[:64] for k in ('version', 'operation', 'outcome'))
                if key not in groups and len(groups) >= 40:
                    key = ('other', 'other', 'other')
                metrics = r.get('metrics') or {}
                values = {k: max(0, int(metrics.get(k, 0))) for k in ('package_bytes', 'reused_bytes')}
                live += 1
                groups[key]['count'] += 1
                for k, value in values.items():
                    groups[key][k] += value
            except (ValueError, TypeError, AttributeError):
                invalid += 1
    return dict(outcome='report', live_records=live, excluded_tests=excluded,
                unclassified=unknown, malformed=invalid, tail_only=truncated,
                groups=[dict(version=k[0], operation=k[1], outcome=k[2], **v) for k, v in sorted(groups.items())],
                note='Bytes are not billed tokens. Legacy origin is unknown; absent preparation records cannot establish savings.')


def telemetry(operation, root, session, result):
    """Only component sizes and outcomes; never copy handoff or verification content."""
    import time
    raw = os.environ.get('CONTEXT_WATCH_RESUME_LOG')
    if raw == '0' or os.environ.get('CONTEXT_WATCH_LOG') == '0':
        return
    path = os.path.expanduser(raw or '~/.context-watch/resumes.jsonl')
    note = ledger.read_session_note(root, session=session)
    record = dict(operation=operation, outcome=result['outcome'], timestamp=time.time(),
                  origin=os.environ.get('CONTEXT_WATCH_ORIGIN', 'live'), version=protocol_version(),
                  project_id=hashlib.sha256(handoff_identity.project_root(root).encode()).hexdigest()[:16],
                  session_id=session, metrics=result.get('metrics', {}),
                  startup_input_tokens=note.get('startup_input_tokens'),
                  observed_input_tokens=note.get('observed_input_tokens'))
    # The Stop typer waits for a resume in its own terminal; a project match alone
    # would count another terminal resuming in the same project.
    terminal = handoff_identity.terminal_id()
    if terminal:
        record['terminal_id'] = terminal
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, 'a') as f:
            f.write(json.dumps(record) + '\n')
    except OSError:
        pass  # optional analytics never makes a completed checkpoint fail


def delivery_metrics(result, root, session, fields=None, *, profile='protocol'):
    """Exact JSON bytes, estimated tokens and headroom against a sampled occupancy.

    Only emitted bytes are added to the host sample: loaded workflow and reused
    content already live in that sample. Schema costs and future reads are unknown.
    """
    metrics = result['metrics']
    def serialized_size():
        return len(render_output(result, profile=profile, fields=fields).encode())
    note = ledger.read_session_note(root, session=session)
    observed, threshold = note.get('observed_occupancy_tokens'), note.get('threshold')
    if type(observed) is int and type(threshold) is int:
        metrics.update(observed_occupancy_tokens=observed, handoff_threshold_tokens=threshold,
                       threshold_source=note.get('threshold_source'), window_tokens=note.get('window'),
                       window_source=note.get('window_source'),
                       occupancy_estimate_basis='host sample + UTF-8 delivery bytes / 4; excludes future schemas and reads')
        # The warning itself contributes to the delivered size.
        if threshold - observed < 60000:
            result.setdefault('warnings', []).append('Estimated working room after resume is below 60000 tokens; narrow deferred reads and inspect re-entry overhead.')
    size = -1
    while size != serialized_size():
        size = serialized_size()
        metrics.update(delivery_bytes=size, estimated_delivery_tokens=(size + 3) // 4)
        if type(observed) is int and type(threshold) is int:
            occupancy = observed + metrics['estimated_delivery_tokens']
            metrics.update(estimated_occupancy_after_resume_tokens=occupancy,
                           estimated_working_room_tokens=threshold - occupancy)
            if threshold - occupancy < 60000 and not any('working room' in w for w in result.get('warnings', [])):
                result.setdefault('warnings', []).append('Estimated working room after resume is below 60000 tokens; narrow deferred reads and inspect re-entry overhead.')
    if result['outcome'] == 'resumed':
        note.update(resume_delivery_tokens=metrics['estimated_delivery_tokens'])
        try:
            write_json(handoff_identity.session_note_path(root, session), note)
        except OSError:
            pass


def save_draft(a):
    """Build the save draft from JSON and flags, and settle a.root; a dict with outcome is a refusal."""
    if a.input or not (a.topic or a.body):
        raw = read_cli_input(a.input or '-')
        draft = decode_state_json(raw)
    else:
        draft = {}
    if not isinstance(draft, dict):
        raise ValueError('Draft must be a JSON object')
    if a.topic:
        draft['topic'] = a.topic
    if a.description:
        draft['description'] = a.description
    if a.body:
        draft['body'] = read_text(a.body)
    if a.attach:
        # path#Lstart-Lend keeps its range so prepare delivers only that excerpt
        attached = [re.fullmatch(r'(.+?)(#L[1-9][0-9]*-L[1-9][0-9]*)?', p).groups('') for p in a.attach]
        missing = [p for p, _ in attached if not os.path.isfile(p)]
        if missing:
            raise ValueError('Attachment not found: ' + ', '.join(missing))
        existing = draft.get('references') or []
        existing = ledger._split_csv(existing) if isinstance(existing, str) else list(existing)
        draft['references'] = existing + [os.path.realpath(p) + lines for p, lines in attached]
    recorded = predecessor_project(draft['predecessor']) if draft.get('predecessor') else ''
    if a.root is None:
        a.root = recorded or '.'
    elif recorded and os.path.realpath(handoff_identity.project_root(a.root)) != os.path.realpath(recorded):
        return dict(outcome='conflict', action='Predecessor belongs to project %s but save targets %s. Drop the root argument to save into the predecessor project, or use a distinct topic without predecessor.'
                    % (recorded, os.path.realpath(handoff_identity.project_root(a.root))))
    return draft


def redirect_save_root(a, explicit):
    """Settle the project a save files under when the root was not named explicitly.

    Returns (refusal, note). A shell in a temp dir (for example where the draft
    lives) must not file the checkpoint there: use the project this session's hooks
    recorded, else refuse. Nothing found in a temp dir (.handoffs/, .git) counts as
    consent, since a stray save or another local user can create it; only an
    explicit root does."""
    if explicit:
        return None, ''
    start = os.path.realpath('.')
    root = os.path.realpath(handoff_identity.project_root(a.root))
    if not (ledger.under_temp_base(root) or (a.root == '.' and ledger.under_temp_base(start))):
        return None, ''
    recorded = ledger.read_project_pointer(getattr(a, 'session', None))
    if recorded and a.root == '.':
        a.root = recorded
        return None, ('Saved under project %s recorded by this session\'s hooks, not the temporary directory %s.'
                      % (recorded, start))
    return dict(outcome='invalid', project=root, action=(
        'The save root %s is in a temporary folder and no project is recorded for this session. Run save from '
        'the project directory, or name the root explicitly (save <root>, e.g. save .) if this folder really '
        'is the project.' % root)), ''


def cli(argv):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    session_p = sub.add_parser('session', description='Read current identity, transcript path and pressure state without modifying hook state or scanning transcripts.')
    session_p.add_argument('--root', default='.')
    review_p = sub.add_parser('review', description='Read a checkpoint review snapshot, or record explicit evidence with --input. Does not contact AgentsRoom.')
    review_p.add_argument('path')
    review_p.add_argument('--input', help='JSON observation file or - for stdin; requires the fingerprint observed during review')
    report_p = sub.add_parser('report', description='Summarize live resume metrics, excluding tests and separating legacy origin.')
    report_p.add_argument('--log', default=os.path.expanduser('~/.context-watch/resumes.jsonl'))
    lookup_p = sub.add_parser('lookup')
    lookup_p.add_argument('root', nargs='?', default='.')
    lookup_p.add_argument('--max-age-days', type=int, default=14)
    lookup_p.add_argument('--offset', type=int, default=0)
    lookup_p.add_argument('--topic')
    lookup_p.add_argument('--session', help='Optional current session identity for read-only ownership hints')
    save_p = sub.add_parser('save', description='Publish a JSON draft: topic (kebab-case), description, body (Markdown with Objective, Current state and Next steps headings). Optional: predecessor, skills, references, optional_references, verify, reason, continuity (items with id/text/status; delegated needs owner; resolved/retired needs evidence). Trusted predecessor dependencies inherit when omitted; [] replaces them. Continuity merges by id; omission or [] retains prior items. Metadata is generated. Use --template for a valid draft; edit its facts before saving.')
    save_p.add_argument('root', nargs='?', help="Default: the predecessor's project, else the current directory's")
    save_p.add_argument('--session')
    save_p.add_argument('--request-id')
    save_p.add_argument('--template', action='store_true', help='Print a valid JSON draft without writing a checkpoint')
    save_p.add_argument('--input', help='JSON draft path or - for stdin; default stdin unless --topic/--body are given')
    save_p.add_argument('--topic', help='Draft topic (kebab-case); overrides the JSON draft')
    save_p.add_argument('--description', help='Draft description; overrides the JSON draft')
    save_p.add_argument('--body', help='Markdown file used as the draft body; overrides the JSON draft')
    save_p.add_argument('--attach', action='append', default=[], help='File the next session must read; repeatable')
    recover_p = sub.add_parser('recover-transfer', description='Bind an untraceable legacy transfer only after explicit user confirmation of the actual resuming terminal.')
    recover_p.add_argument('path')
    recover_p.add_argument('--root', default='.')
    recover_p.add_argument('--session')
    recover_p.add_argument('--previous-session', required=True)
    recover_p.add_argument('--resumed-at', required=True)
    recover_p.add_argument('--fingerprint', required=True, help='Exact checkpoint fingerprint from resolve --json; binds the user confirmation to unchanged content')
    recover_p.add_argument('--confirm-holder', action='store_true')
    repair_p = sub.add_parser('repair', description='Complete publication from authenticated durable intent; no original draft required.')
    repair_p.add_argument('path')
    repair_p.add_argument('--root', default='.')
    repair_p.add_argument('--session')
    prepare_p = sub.add_parser('prepare')
    prepare_p.add_argument('path')
    prepare_p.add_argument('--root', default='.')
    prepare_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    prepare_p.add_argument('--execute', action='store_true')
    prepare_p.add_argument('--exact', action='store_true', help='Refuse a path redirect to a different authoritative checkpoint')
    prepare_p.add_argument('--reuse-receipt', help='Receipt from content still in this session context; omit after context loss')
    prepare_p.add_argument('--catalog', help='JSON installed skills mapping plus already-loaded canonical paths')
    prepare_p.add_argument('--budget-bytes', type=int, default=PACKAGE_BYTES, help='Recommended package size in bytes; advisory only')
    ack_p = sub.add_parser('acknowledge')
    ack_p.add_argument('path')
    ack_p.add_argument('--root', default='.')
    ack_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    verify_p = sub.add_parser('verify')
    verify_p.add_argument('path')
    verify_p.add_argument('--root', default='.')
    verify_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    verify_p.add_argument('--timeout', type=float, default=60)
    verify_p.add_argument('--confirm-verify', action='store_true', help='The user approved running this untrusted checkpoint\'s verify command')
    resume_p = sub.add_parser('resume', description='Select, prepare, verify and acknowledge a handoff in one call; the result says what to do next.')
    resume_p.add_argument('target', nargs='?', help='Topic or path; default: the handoff lookup selects')
    resume_p.add_argument('--root', default='.')
    resume_p.add_argument('--exact', action='store_true', help='Refuse path redirection before replay, verification selection or preparation')
    resume_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    resume_p.add_argument('--budget-bytes', type=int, default=PACKAGE_BYTES, help='Recommended package size in bytes; advisory only')
    resume_p.add_argument('--confirm-verify', action='store_true', help='The user approved running the verify command of a checkpoint this machine did not save')
    resume_p.add_argument('--catalog', help='JSON installed skills mapping plus paths already loaded in this context')
    resume_p.add_argument('--reuse-receipt', help='Receipt for body/references still in this session context; omit after context loss')
    resume_p.add_argument('--legacy-next-step', action='store_true', help='Also emit the Next steps text (duplicates body) for older consumers')
    subres_p = sub.add_parser('subagent-resume', description="Continue a subagent's checkpoint by its agent_id; claims it for this session once (G36).")
    subres_p.add_argument('agent_id')
    subres_p.add_argument('--root', default='.')
    subres_p.add_argument('--session', help='Parent session; default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    wait_p = sub.add_parser('wait', description='Poll until the newest handoff for a topic or path is saved/open or resumed.')
    wait_p.add_argument('target', help='Topic or path')
    wait_p.add_argument('--status', required=True, choices=('saved', 'open', 'resumed'))
    wait_p.add_argument('--root', default='.')
    wait_p.add_argument('--timeout', type=float, default=600)
    wait_p.add_argument('--interval', type=float, default=2)
    note_p = sub.add_parser('note', description='Record a fact learned after publishing; appends a sealed line to <checkpoint>.notes.jsonl. Never edit .handoffs/*.md.')
    note_p.add_argument('path', help='Checkpoint path or topic')
    note_p.add_argument('--root', default='.')
    note_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    note_src = note_p.add_mutually_exclusive_group(required=True)
    note_src.add_argument('--text')
    note_src.add_argument('--input', help='File with the note text; - for stdin')
    run_reg_p = sub.add_parser('run-register', description='Register a long-running process (suite, verifier, build) so a handoff carries it and a restart holds while it runs. The kit never kills or re-runs it.')
    run_reg_p.add_argument('--root', default='.')
    run_reg_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    run_src = run_reg_p.add_mutually_exclusive_group(required=False)
    run_src.add_argument('--pid', type=int)
    run_src.add_argument('--command-id', help='AgentsRoom commands_* id when there is no pid')
    run_reg_p.add_argument('--log', required=True, help='Log the successor reads the result from')
    run_reg_p.add_argument('--cmd', default='', help='The command line, for the successor to read')
    run_reg_p.add_argument('--cwd', default='.', help='Working directory of the run; a relative --log or --rc-file resolves against it')
    run_reg_p.add_argument('--rc-file', help='File the process writes its exit status to')
    run_ab_p = sub.add_parser('run-abandon', description='Release a registered run so it stops holding restarts; the process is not signalled.')
    run_ab_p.add_argument('run_id')
    run_ab_p.add_argument('--reason', required=True)
    run_ab_p.add_argument('--root', default='.')
    run_ab_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    run_ls_p = sub.add_parser('run-list', description='List runs registered by this session or terminal with their live state.')
    run_ls_p.add_argument('--root', default='.')
    run_ls_p.add_argument('--session', help='Default: $HANDOFF_SESSION_ID, else the session the hooks recorded for this terminal')
    history_p = sub.add_parser('history')
    history_p.add_argument('root', nargs='?', default='.')
    history_p.add_argument('--topic')
    history_p.add_argument('--offset', type=int, default=0)
    history_p.add_argument('--limit', type=int, default=10)
    for parser in (session_p, lookup_p, save_p, prepare_p, ack_p, verify_p, resume_p):
        parser.add_argument('--fields', help='Comma-separated optional top-level keys; diagnostics and successful delivery context are always included')
    a = p.parse_args(argv)
    if a.command == 'review':
        from handoff_review import record_review
        try:
            if a.input is None:
                result = dict(outcome='review-read', **read_review(a.path))
            else:
                observation = decode_state_json(read_cli_input(a.input))
                result = dict(outcome='review-recorded', **record_review(a.path, **observation))
        except (OSError, ValueError, TypeError, ledger.ConflictError) as exc:
            emit_output(dict(outcome='invalid', action=str(exc)[:500]))
            return 1
        emit_output(result, profile='protocol')
        return 0
    if a.command == 'session':
        result = session_info(a.root)
        if a.fields:
            keep = {'outcome', 'action'} | set(ledger._split_csv(a.fields))
            result = {k: v for k, v in result.items() if k in keep}
        emit_output(result)
        return 0
    if a.command == 'report':
        try:
            result = telemetry_report(a.log)
        except FileNotFoundError:
            result = dict(outcome='no-data', action='No telemetry log exists; no delivery measurements are available.')
        except OSError as exc:
            result = dict(outcome='unavailable', action='Cannot read telemetry: ' + str(exc)[:300])
        emit_output(result)
        return exit_status('report', result['outcome'])
    if a.command == 'save':
        if a.template:
            emit_output(dict(topic='task-checkpoint', description='Replace with the actual task state.',
                body='## Objective\nState the authorized goal.\n## Constraints\nList the limits the next session must keep.\n## Current state\nRecord verified evidence.\n## Decisions\nRecord choices already made and why.\n## Pending operations\nName any operation started but not confirmed, or None.\n## Next steps\nName the exact next action; put files it edits or depends on in references as path#Lstart-Lend.\n',
                references=[], skills=[],
                continuity=[dict(id='goal', text='Replace with the original authorized goal and durable constraints.', status='open')]))
            return 0
    root_note = ''
    if a.command == 'save':
        explicit_root = a.root is not None  # positional default is None, so `save .` stays explicit
        try:
            draft = save_draft(a)
        except (OSError, ValueError) as exc:
            emit_output(protocol_failure('save', dict(outcome='invalid', action=str(exc)[:500] + '; correct the input and retry.')))
            return 1
        if isinstance(draft, dict) and draft.get('outcome'):
            emit_output(protocol_failure('save', draft))
            return 1
    if hasattr(a, 'session'):
        recorded = terminal_session(getattr(a, 'root', '.'))
        host = handoff_identity.host_session()
        chosen = recorded or host or a.session or default_session(getattr(a, 'root', '.'))
        retry = False
        if a.command == 'save' and a.session and chosen != a.session:
            request = a.request_id or hashlib.sha256(json.dumps(draft, sort_keys=True).encode()).hexdigest()[:32]
            retry = original_retry_session(a.root, a.session, request)
        if retry:
            print('Finishing the interrupted save of session %s from this terminal.' % a.session, file=sys.stderr)
            chosen = a.session
        elif recorded and a.session and a.session != recorded:
            print('Using hook-recorded session %s instead of differing --session %s.'
                  % (recorded, a.session), file=sys.stderr)
        elif not recorded and host and a.session and a.session != host:
            print('Using current host session %s instead of differing --session %s.' % (host, a.session), file=sys.stderr)
        a.session = chosen
        if not a.session and a.command != 'lookup':
            result = dict(NO_SESSION)
            if a.command == 'prepare':
                result.update(requested_path=a.path, redirected=False)
            emit_output(protocol_failure(a.command, result))
            return 1
    if a.command == 'save':
        refused, root_note = redirect_save_root(a, explicit_root)
        if refused:
            emit_output(protocol_failure('save', refused))
            return 1
        if root_note:
            print(root_note, file=sys.stderr)
    try:
        if a.command == 'history':
            result = history(a.root, a.topic, a.offset, a.limit)
        elif a.command == 'recover-transfer':
            result = recover_transfer(a.path, a.root, a.session, a.previous_session, a.resumed_at, a.fingerprint, a.confirm_holder)
        elif a.command == 'repair':
            result = repair(a.path, a.root, a.session)
        elif a.command == 'verify':
            result = verify(a.path, a.root, a.session, a.timeout, a.confirm_verify)
        elif a.command == 'prepare':
            catalog = load_state_json(a.catalog) if a.catalog else None
            result = prepare(a.path, a.root, a.session, a.execute, catalog, a.budget_bytes, a.reuse_receipt, a.exact)
        elif a.command == 'acknowledge':
            result = acknowledge(a.path, a.root, a.session)
        elif a.command == 'note':
            text = a.text if a.text is not None else (sys.stdin.read() if a.input == '-' else read_text(a.input))
            result = note(a.path, a.root, a.session, text)
        elif a.command == 'run-register':
            result = run_register(a.root, a.session, a.cmd, a.log, a.cwd, a.pid, a.command_id, a.rc_file)
        elif a.command == 'run-abandon':
            result = run_abandon(a.root, a.run_id, a.reason, a.session)
        elif a.command == 'run-list':
            result = run_list(a.root, a.session)
        elif a.command == 'wait':
            result = wait(a.root, a.target, a.status, a.timeout, a.interval)
        elif a.command == 'subagent-resume':
            result = subagent_resume(a.root, a.session, a.agent_id)
        elif a.command == 'resume':
            catalog = load_state_json(a.catalog) if a.catalog else None
            result = resume(a.root, a.session, a.target, a.budget_bytes, a.confirm_verify, catalog,
                            a.reuse_receipt, a.legacy_next_step or 'next_step' in ledger._split_csv(a.fields or ''), a.exact)
        elif a.command == 'save':
            request = a.request_id or hashlib.sha256(json.dumps(draft, sort_keys=True).encode()).hexdigest()[:32]
            result = save(a.root, a.session, request, draft)
            if root_note:
                result['warnings'] = list(result.get('warnings') or []) + [root_note]
        else:
            result = lookup(a.root, a.max_age_days, a.offset, a.topic, session=a.session, auto_close=True)
    except (OSError, ledger.ConflictError, ValueError, TypeError, KeyError) as exc:
        result = dict(outcome='blocked', action=str(exc)[:500] + '; preserve the draft/checkpoint and restore access or correct the input before retrying. Do not clear or adopt.')
    if a.command == 'prepare':
        result.setdefault('requested_path', a.path)
        result.setdefault('redirected', False)
    result.setdefault('project', handoff_identity.project_root(getattr(a, 'root', '.')))  # shows where a 'none' looked
    protocol_failure(a.command, result)  # #173: retryable [+ report_to] on save/resume failures; drops the private cause
    if a.command == 'resume' and result['outcome'] == 'resumed':
        delivery_metrics(result, a.root, a.session, a.fields)
    telemetry(a.command, a.root, getattr(a, 'session', None), result)
    delivered_path = result.get('path')
    emit_output(result, profile='protocol', fields=getattr(a, 'fields', None))
    sys.stdout.flush()
    if a.command == 'resume' and result['outcome'] == 'resumed':
        try:
            delivered(a.root, delivered_path, a.session)
        except (OSError, ValueError, TypeError, KeyError):
            pass  # Keep pending replay if post-delivery diagnostics cannot persist.
    return exit_status('protocol', result['outcome'], a.command)


if __name__ == '__main__':
    sys.exit(cli(sys.argv[1:]))
