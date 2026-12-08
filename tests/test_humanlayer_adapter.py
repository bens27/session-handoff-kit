"""Manual host boundary: real CLI subprocesses, isolated HOME and fake host API."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
HOOKS = REPO / 'skills/session-handoff/hooks'
ADAPTER = HOOKS / 'humanlayer_adapter.py'
BODY = '## Objective\nContinue.\n## Current state\nSaved.\n## Next steps\nWrite expected.txt.\n'


class HumanLayerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        self.root = self.home / 'project with spaces'
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(
            ('HANDOFF_', 'CONTEXT_WATCH_', 'HUMANLAYER_', 'RIPTIDE_', 'CODEX_', 'AGENTSROOM_', 'HERDR_'))}
        self.env.update(HOME=str(self.home), TMPDIR=str(self.home), HANDOFF_PROCESS_ANCHOR='0',
                        HUMANLAYER_SESSION_ID='source', HUMANLAYER_SESSION_EXPIRES='9999999999',
                        RIPTIDE_DAEMON_EXPECTED_IDENTITY=json.dumps(dict(hostId='host')),
                        CONTEXT_WATCH_LOG='0', CONTEXT_WATCH_RESUME_LOG='0', CONTEXT_WATCH_JEV='0')
        self.rows = [self.row('source'), self.row('successor')]
        self.task_row = dict(id='task', workspace_id='workspace', default_working_directory=str(self.root))
        self.events = []
        self.event_mode = ''
        self.host = self.home / 'host.json'
        self.host_log = self.home / 'host-calls.jsonl'
        self.fake = self.home / 'humanlayer'
        self.fake.write_text('#!' + sys.executable + '\nimport json,sys,time\nfrom pathlib import Path\n'
                             'assert sys.argv[1:3] == ["api", "sync"] and sys.argv[3] in ("sessions", "tasks", "conversation-events")\n'
                             'with Path(__file__).with_name("host-calls.jsonl").open("a") as log: log.write(json.dumps(sys.argv[1:])+"\\n")\n'
                             'data=json.loads(Path(__file__).with_name("host.json").read_text())\n'
                             'mode=data.get("event_mode", "") if sys.argv[3] == "conversation-events" else ""\n'
                             'if mode == "timeout": time.sleep(60)\n'
                             'if mode == "oversize": print("x"*1000001); sys.exit(0)\n'
                             'if mode == "malformed": print("NOT JSON SECRET"); sys.exit(0)\n'
                             'if mode == "nested": print("["*2000+"0"+"]"*2000); sys.exit(0)\n'
                             'if mode == "failure": print("SECRET", file=sys.stderr); sys.exit(1)\n'
                             'print(json.dumps(data[sys.argv[3]]))\n')
        self.fake.chmod(0o700)
        self.env['PATH'] = str(self.home) + os.pathsep + self.env['PATH']

    def row(self, session, **extra):
        return dict(id=session, task_id='task', host_id='host', working_directory=str(self.root),
                    coding_agent='codelayer', provider='codex', status='running', **extra)

    def call(self, request, session='source', operation='dispatch', collect=False, binding=None):
        self.host.write_text(json.dumps(dict(sessions=dict(rows=self.rows), tasks=dict(rows=[
            self.task_row]),
            **{'conversation-events': dict(rows=self.events), 'event_mode': self.event_mode})))
        env = dict(self.env)
        if session is None:
            env.pop('HUMANLAYER_SESSION_ID', None)
        else:
            env['HUMANLAYER_SESSION_ID'] = session
        binding = binding or dict(session_id='source', workspace_id='workspace', host_id='host')
        args = (['--collect-snapshots'] + [arg for key, value in binding.items()
                                         for arg in ('--' + key.replace('_', '-'), value)]) if collect else []
        p = subprocess.run([sys.executable, '-B', str(ADAPTER), operation, '--root', str(self.root),
                            '--task-id', 'task', '--input', '-', *args], input=json.dumps(request),
                           cwd=self.root, env=env, text=True, capture_output=True, timeout=30)
        self.assertTrue(p.stdout.strip(), p.stderr)
        return p.returncode, json.loads(p.stdout)

    def test_snapshot_collection_projects_real_fields_without_certifying_call_semantics(self):
        self.rows[0].update(context_window_tokens=98275, context_window_limit=258400,
                            is_compacting=False, model='gpt-6.1-sol', effort='medium',
                            permissions_mode='bypass', fast_mode=False,
                            model_usage={'secret-accounting': 'must-not-export'})
        self.events = [dict(id='event', session_id='source', task_id='task', event_type='message',
                            role='assistant', input_tokens=None, output_tokens=None, run_index=None,
                            created_at='1796692189294', content='PRIVATE CONVERSATION',
                            tool_input_json={'token': 'SECRET'})]
        code, out = self.call({}, operation='capabilities', collect=True)
        self.assertEqual(code, 0, out)
        snapshots = out['snapshots']
        self.assertEqual(snapshots['outcome'], 'collected')
        self.assertEqual(snapshots['context']['context_window_tokens'], 98275)
        self.assertEqual(snapshots['context']['context_window_limit'], 258400)
        self.assertIs(snapshots['context']['is_compacting'], False)
        self.assertTrue(snapshots['context']['available'])
        self.assertEqual(snapshots['settings']['model'], 'gpt-6.1-sol')
        self.assertIs(snapshots['settings']['fast_mode'], False)
        self.assertEqual(snapshots['events']['rows'][0]['id'], 'event')
        self.assertIsNone(snapshots['events']['rows'][0]['input_tokens'])
        self.assertFalse(out['observation']['available'])
        self.assertIsNone(out['observation']['occupancy_tokens'])
        self.assertFalse(out['automatic_enabled'])
        self.assertNotIn('PRIVATE', json.dumps(out))
        self.assertNotIn('SECRET', json.dumps(out))
        self.assertNotIn('secret-accounting', json.dumps(out))
        calls = [json.loads(line) for line in self.host_log.read_text().splitlines()]
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[-1][:5], ['api', 'sync', 'conversation-events', '--session-id', 'source'])
        self.assertEqual(calls[-1][5:7], ['--limit', '6'])
        self.assertEqual(json.loads(calls[-1][8]), dict(field=['created_at'], direction='desc', nulls='last'))
        self.assertFalse((self.root / '.handoffs').exists())

    def test_snapshot_collection_is_opt_in_and_checks_all_bindings_before_event_reads(self):
        self.call({'collect_snapshots': True}, operation='capabilities')
        self.assertEqual(len(self.host_log.read_text().splitlines()), 2)
        for field in ('session_id', 'workspace_id', 'host_id'):
            with self.subTest(field=field):
                binding = dict(session_id='source', workspace_id='workspace', host_id='host')
                binding[field] = 'foreign'
                code, out = self.call({}, operation='capabilities', collect=True, binding=binding)
                self.assertEqual((code, out['reason']), (1, 'snapshot-binding-mismatch'))
        code, out = self.call({}, operation='capabilities', collect=True,
                              binding=dict(session_id='source', host_id='host'))
        self.assertEqual((code, out['reason']), (1, 'snapshot-binding-required'))
        self.rows[0]['working_directory'] = str(self.home)
        _, out = self.call({}, operation='capabilities', collect=True)
        self.assertEqual(out['snapshots']['outcome'], 'unavailable')
        calls = [json.loads(line) for line in self.host_log.read_text().splitlines()]
        self.assertNotIn('conversation-events', [c[2] for c in calls])

    def test_snapshot_unknown_and_malformed_fields_never_become_zero_or_defaults(self):
        for values in ({}, dict(context_window_tokens=True, context_window_limit='258400',
                                is_compacting=0, model='', effort=[], fast_mode=1, permissions_mode=None),
                       dict(context_window_tokens=-1, context_window_limit=0)):
            with self.subTest(values=values):
                self.rows[0] = self.row('source', **values)
                _, out = self.call({}, operation='capabilities', collect=True)
                snapshots = out['snapshots']
                self.assertIsNone(snapshots['context']['context_window_tokens'])
                self.assertIsNone(snapshots['context']['context_window_limit'])
                self.assertIsNone(snapshots['context']['is_compacting'])
                self.assertFalse(snapshots['context']['available'])
                self.assertIsNone(snapshots['settings']['model'])
                self.assertIsNone(snapshots['settings']['fast_mode'])
                self.assertIn('permissions_mode', snapshots['settings']['unavailable_fields'])
                self.assertFalse(out['observation']['available'])
        self.rows[0] = self.row('source', context_window_tokens=300, context_window_limit=200,
                                is_compacting=True)
        _, out = self.call({}, operation='capabilities', collect=True)
        self.assertFalse(out['snapshots']['context']['available'])
        self.assertIsNone(out['observation']['occupancy_tokens'])

    def test_snapshot_event_failures_are_partial_bounded_and_never_retried(self):
        self.rows[0].update(context_window_tokens=98275, context_window_limit=258400, is_compacting=False)
        for mode in ('malformed', 'nested', 'failure', 'oversize', 'timeout'):
            with self.subTest(mode=mode):
                self.event_mode = mode
                self.host_log.unlink(missing_ok=True)
                code, out = self.call({}, operation='capabilities', collect=True)
                self.assertEqual(code, 0, out)
                self.assertEqual(out['snapshots']['outcome'], 'partial')
                self.assertEqual(out['snapshots']['context']['context_window_tokens'], 98275)
                self.assertEqual(out['snapshots']['events']['rows'], [])
                self.assertFalse(out['snapshots']['events']['available'])
                self.assertEqual(out['snapshots']['events']['refusal']['reason'], 'host-evidence-unavailable')
                self.assertNotIn('SECRET', json.dumps(out))
                self.assertEqual(len(self.host_log.read_text().splitlines()), 3)
                self.assertFalse(out['automatic_enabled'])

    def test_snapshot_event_binding_duplicates_and_row_bound_fail_closed(self):
        event = dict(id='event', session_id='source', task_id='task', created_at='1796692189294')
        for events in ([dict(event, session_id='foreign')], [dict(event, task_id='foreign')],
                       [dict(event, id=None)], [dict(event, id='x' * 201)],
                       [event, event], [event] * 7, ['malformed']):
            with self.subTest(events=events):
                self.events = events
                _, out = self.call({}, operation='capabilities', collect=True)
                self.assertEqual(out['snapshots']['outcome'], 'partial')
                self.assertFalse(out['snapshots']['events']['available'])
                self.assertEqual(out['snapshots']['events']['rows'], [])
                self.assertFalse(out['operations']['pressure_notice']['available'])

    def test_nonnull_event_token_fields_are_still_only_snapshots(self):
        self.events = [dict(id='event', session_id='source', task_id='task', input_tokens=123,
                            output_tokens=45, run_index=2, created_at='1796692189294',
                            capabilities={'live': True}, completed_call=True)]
        _, out = self.call({}, operation='capabilities', collect=True)
        self.assertEqual(out['snapshots']['events']['rows'][0]['input_tokens'], 123)
        self.assertEqual(out['snapshots']['semantics'], dict(last_call_proven=False, reset_order_proven=False,
                                                          instruction_consumption_proven=False))
        self.assertIsNone(out['observation']['occupancy_tokens'])
        self.assertFalse(out['automatic_transition']['available'])

    def test_snapshot_null_workspace_is_explicit_not_an_omitted_binding(self):
        self.task_row['workspace_id'] = None
        binding = dict(session_id='source', workspace_id='null', host_id='host')
        code, out = self.call({}, operation='capabilities', collect=True, binding=binding)
        self.assertEqual(code, 0, out)
        self.assertIsNone(out['snapshots']['identity']['workspace_id'])
        self.host_log.unlink()
        self.task_row.pop('workspace_id')
        _, out = self.call({}, operation='capabilities', collect=True, binding=binding)
        self.assertEqual(out['snapshots']['outcome'], 'unavailable')
        self.assertFalse(out['manual']['available'])
        self.assertEqual(len(self.host_log.read_text().splitlines()), 2)

    def test_capability_probe_preserves_private_partial_evidence_and_rejects_symlinks(self):
        self.host.write_text(json.dumps(dict(sessions=dict(rows=self.rows), tasks=dict(rows=[
            dict(id='task', workspace_id='workspace')]), event_mode='malformed')))
        record = self.home / 'partial.json'
        args = [sys.executable, '-B', str(REPO / 'tests/probe_humanlayer.py'), 'capabilities',
                '--root', str(self.root), '--task-id', 'task', '--session-id', 'source',
                '--workspace-id', 'workspace', '--host-id', 'host', '--record', str(record),
                '--limits', 'fixture only', '--fixture-only']
        p = subprocess.run(args, env=self.env, cwd=self.root, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out['outcome'], 'partial')
        self.assertEqual(out['evidence_level'], 'fixture-only')
        self.assertFalse(out['live_trace_proven'])
        self.assertEqual(out['collected']['conversation_events'], 0)
        self.assertEqual(json.loads(record.read_text()), out)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('SECRET', record.read_text())
        self.assertFalse((self.root / '.handoffs').exists())
        self.host_log.unlink()
        record.unlink()
        target = self.home / 'do-not-overwrite'
        target.write_text('preserve')
        record.symlink_to(target)
        p = subprocess.run(args, env=self.env, cwd=self.root, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertFalse(self.host_log.exists())
        self.assertEqual(target.read_text(), 'preserve')

    def test_capabilities_separate_manual_from_unsupported_automatic_operations(self):
        self.env['HANDOFF_AUTO'] = '1'
        code, out = self.call({}, operation='capabilities')
        self.assertEqual(code, 0, out)
        self.assertEqual(out['outcome'], 'assessed')
        self.assertTrue(out['manual']['available'])
        self.assertEqual(out['manual']['identity']['session_id'], 'source')
        self.assertFalse(out['observation']['available'])
        self.assertIsNone(out['observation']['occupancy_tokens'])
        self.assertFalse(out['automatic_transition']['available'])
        self.assertFalse(out['automatic_enabled'])
        for operation in ('pressure_notice', 'automatic_transition'):
            self.assertFalse(out['operations'][operation]['available'])
            self.assertTrue(out['operations'][operation]['refusals'])
        self.assertFalse((self.root / '.handoffs').exists())
        self.assertFalse((self.home / '.context-watch').exists())

    def test_capabilities_do_not_trust_host_shaped_claims_or_bad_identity(self):
        self.rows[0].update(capabilities={'live': True, 'automatic': True},
                            usage={'total_tokens': 0}, lifecycle={'ordered': True})
        _, out = self.call({'live': True}, operation='capabilities')
        self.assertFalse(out['observation']['available'])
        self.assertIsNone(out['observation']['occupancy_tokens'])
        for field, value in (('HUMANLAYER_SESSION_EXPIRES', '0'),
                             ('HUMANLAYER_SESSION_EXPIRES', 'not-a-time'),
                             ('RIPTIDE_DAEMON_EXPECTED_IDENTITY', '[]')):
            with self.subTest(field=field, value=value):
                old = self.env[field]
                self.env[field] = value
                code, out = self.call({}, operation='capabilities')
                self.assertEqual(code, 0, out)
                self.assertFalse(out['manual']['available'])
                self.assertFalse(out['automatic_enabled'])
                self.assertEqual(out['operations']['save']['refusals'][0]['reason'], 'identity-unavailable')
                self.env[field] = old
        self.rows[0]['workspace_id'] = 'foreign'
        _, out = self.call({}, operation='capabilities')
        self.assertFalse(out['manual']['available'])
        self.assertEqual(out['operations']['save']['refusals'][0]['reason'], 'identity-conflict')

    def test_capabilities_report_missing_malformed_and_conflicting_manual_evidence(self):
        for rows in ([], ['not-an-object'], [self.row('source'), self.row('source')]):
            with self.subTest(rows=rows):
                self.rows = rows
                code, out = self.call({}, operation='capabilities')
                self.assertEqual(code, 0, out)
                self.assertFalse(out['manual']['available'])
                self.assertEqual(out['operations']['save']['refusals'][0]['reason'], 'host-evidence-unavailable')
                self.assertIsNone(out['observation']['occupancy_tokens'])
        self.rows = [self.row('source')]
        self.env['CODEX_THREAD_ID'] = 'foreign-native-thread'
        _, out = self.call({}, operation='capabilities')
        self.assertFalse(out['manual']['available'])
        self.assertEqual(out['operations']['manual_resume']['refusals'][0]['reason'], 'identity-conflict')
        self.env.pop('CODEX_THREAD_ID')
        _, out = self.call({}, session=None, operation='capabilities')
        self.assertFalse(out['manual']['available'])
        self.assertEqual(out['operations']['save']['refusals'][0]['reason'], 'identity-unavailable')

    def test_capability_probe_collects_snapshots_with_opt_in_but_never_certifies_live(self):
        self.host.write_text(json.dumps(dict(sessions=dict(rows=self.rows), tasks=dict(rows=[
            dict(id='task', workspace_id='workspace')]), **{'conversation-events': dict(rows=[])})))
        record = self.home / 'capabilities.json'
        common = [sys.executable, str(REPO / 'tests/probe_humanlayer.py'), 'capabilities',
                  '--root', str(self.root), '--task-id', 'task', '--session-id', 'source',
                  '--workspace-id', 'workspace', '--host-id', 'host', '--record', str(record),
                  '--limits', 'fixture: no model calls']
        def probe(*flags):
            return subprocess.run(common + list(flags), env=self.env, cwd=self.root,
                                  text=True, capture_output=True, timeout=30)
        missing = probe('--live')
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn('--live --disposable-task', json.loads(missing.stdout)['action'])
        self.assertFalse(record.exists())
        result = probe('--fixture-only')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out['outcome'], 'observed')
        self.assertEqual(out['reason'], 'call-contract-unproven')
        self.assertEqual(out['evidence_level'], 'fixture-only')
        self.assertEqual(out['collected'], {'completed_calls': 0, 'lifecycle_events': 0, 'instructions': 0,
                                           'session_snapshots': 1, 'conversation_events': 0})
        self.assertFalse(out['live_trace_proven'])
        self.assertEqual(json.loads(record.read_text()), out)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        before = record.read_bytes()
        repeated = probe('--live', '--disposable-task')
        self.assertNotEqual(repeated.returncode, 0)
        self.assertEqual(record.read_bytes(), before)
        record.unlink()
        mismatch = probe('--fixture-only', '--session-id', 'foreign')
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertFalse(record.exists())
        # These flags still use the isolated fake host, not a live invocation.
        opted_in = probe('--live', '--disposable-task')
        self.assertEqual(opted_in.returncode, 0, opted_in.stdout + opted_in.stderr)
        opted_in_report = json.loads(opted_in.stdout)
        self.assertEqual(opted_in_report['evidence_level'], 'host-snapshots-not-live-contract-proof')
        self.assertFalse(opted_in_report['live_trace_proven'])
        self.assertFalse(opted_in_report['assessment']['automatic_enabled'])

    def save(self):
        code, out = self.call(dict(operation='save', draft=dict(topic='work', description='Work',
                                                               body=BODY, suggested_skills=[], verify='true')))
        self.assertEqual((code, out['code']), (0, 'saved'), out)
        return out

    def test_manual_save_and_distinct_exact_resume_without_native_codex(self):
        saved = self.save()
        self.assertIn('source', Path(saved['path']).read_text())
        self.assertEqual(saved['humanlayer']['workspace_id'], 'workspace')
        self.assertEqual(saved['transition']['kind'], 'new-session')
        self.assertIn(saved['path'], saved['resume_prompt'])
        request = dict(operation='resume', target=saved['path'], authorization=dict(source='user'))
        code, out = self.call(request, 'successor')
        self.assertEqual((code, out['outcome']), (0, 'resumed'), out)
        self.assertEqual(out['verification']['outcome'], 'verified')
        self.assertEqual(out['path'], saved['path'])
        self.assertEqual(out['body'], BODY)
        self.assertIn('resumed_by: successor', Path(saved['path']).read_text())

    def test_missing_identity_refuses_before_publication(self):
        code, out = self.call(dict(operation='save'), None)
        self.assertEqual((code, out['reason']), (1, 'identity-unavailable'), out)
        self.assertFalse((self.root / '.handoffs').exists())

    def test_identical_source_save_retry_after_resume_does_not_request_new_session(self):
        saved = self.save()
        request = dict(operation='resume', target=saved['path'], authorization=dict(source='user'))
        code, resumed = self.call(request, 'successor')
        self.assertEqual((code, resumed['outcome']), (0, 'resumed'), resumed)

        retried = self.save()
        self.assertEqual(retried['path'], saved['path'])
        self.assertEqual(retried['checkpoint_id'], saved['checkpoint_id'])
        self.assertEqual(retried['transition']['kind'], 'none')
        self.assertIn('without restarting', retried['transition']['action'])
        self.assertIn('without restarting', retried['next_action']['text'])
        self.assertNotIn('manually open', retried['next_action']['text'])
        self.assertNotIn('HumanLayer manual adapter', retried['resume_prompt'])

    def test_stale_conflicting_and_wrong_worktree_evidence_refuse(self):
        for field, value, reason in (
                ('HUMANLAYER_SESSION_EXPIRES', '0', 'identity-unavailable'),
                ('HANDOFF_SESSION_ID', 'foreign', 'identity-conflict'),
                ('CODEX_THREAD_ID', 'native-thread', 'identity-conflict')):
            with self.subTest(field=field):
                self.env[field] = value
                code, out = self.call(dict(operation='save'))
                self.assertEqual((code, out['reason']), (1, reason), out)
                self.env.pop(field)
                self.env['HUMANLAYER_SESSION_EXPIRES'] = '9999999999'
        self.rows[0]['status'] = 'ready_for_input'
        self.assertEqual(self.call(dict(operation='save'))[1]['reason'], 'identity-conflict')
        self.rows[0]['status'] = 'running'
        self.rows[0]['working_directory'] = str(self.home)
        self.assertEqual(self.call(dict(operation='save'))[1]['reason'], 'worktree-mismatch')
        self.assertFalse((self.root / '.handoffs').exists())

    def test_same_source_and_unauthorized_or_synthetic_successor_refuse(self):
        saved = self.save()
        request = dict(operation='resume', target=saved['path'], authorization=dict(source='user'))
        self.assertEqual(self.call(request)[1]['reason'], 'successor-identity-mismatch')
        self.assertEqual(self.call(request, 'synthetic-impostor')[1]['reason'], 'identity-unavailable')
        request.pop('authorization')
        self.assertEqual(self.call(request, 'successor')[1]['reason'], 'authorization-required')
        self.assertNotIn('resumed_by:', Path(saved['path']).read_text())

    def test_missing_ambiguous_and_foreign_host_evidence_refuse(self):
        for rows in ([], [self.row('source'), self.row('source')]):
            self.rows = rows
            self.assertEqual(self.call(dict(operation='save'))[1]['reason'], 'host-evidence-unavailable')
        self.rows = [self.row('source')]
        self.rows[0]['task_id'] = 'foreign'
        self.assertEqual(self.call(dict(operation='save'))[1]['reason'], 'identity-conflict')

    def test_holds_and_repeated_delivery_do_not_bypass_dispatch(self):
        saved = self.save()
        request = dict(operation='resume', target=saved['path'], authorization=dict(source='user'))
        env = dict(self.env, HANDOFF_TERMINAL_ID='humanlayer-successor')
        subprocess.run([sys.executable, str(HOOKS / 'handoff_ledger.py'), 'hold', '--root', str(self.root),
                        '--scope', 'project', '--reason', 'wait'], env=env, capture_output=True, check=True)
        self.assertEqual(self.call(request, 'successor')[1]['code'], 'held')
        subprocess.run([sys.executable, str(HOOKS / 'handoff_ledger.py'), 'release', '--scope', 'project',
                        '--root', str(self.root)], env=env, capture_output=True, check=True)
        self.assertEqual(self.call(request, 'successor')[1]['outcome'], 'resumed')
        repeated = self.call(request, 'successor')[1]
        self.assertEqual(repeated['code'], 'target_closed')
        self.assertNotIn('body', repeated)

    def test_retrieve_is_read_only_and_never_authorizes_next_steps(self):
        saved = self.save()
        code, out = self.call(dict(operation='retrieve', target=saved['path']), 'successor')
        self.assertEqual(code, 0, out)
        self.assertEqual(out['body'], BODY)
        self.assertNotIn('claim_owner:', Path(saved['path']).read_text())

    def test_source_runtime_and_workspace_must_match(self):
        saved = self.save()
        request = dict(operation='resume', target=saved['path'], authorization=dict(source='user'))
        for field, value in (('provider', 'anthropic'), ('workspace_id', 'foreign')):
            with self.subTest(field=field):
                self.rows[0][field] = value
                code, out = self.call(request, 'successor')
                self.assertEqual((code, out.get('reason')), (1, 'source-binding-mismatch'), out)
                self.rows[0] = self.row('source')
        self.assertNotIn('resumed_by:', Path(saved['path']).read_text())

    def test_modified_publication_never_runs_verification(self):
        saved = self.save()
        path = Path(saved['path'])
        path.write_text(path.read_text().replace('verify: true', 'verify: touch forbidden'))
        code, out = self.call(dict(operation='resume', target=str(path),
                                   authorization=dict(source='user')), 'successor')
        self.assertEqual((code, out.get('reason')), (1, 'checkpoint-untrusted'), out)
        self.assertFalse((self.root / 'forbidden').exists())

    def test_fixture_probe_checks_receipts_without_claiming_live_proof(self):
        self.host.write_text(json.dumps(dict(sessions=dict(rows=self.rows), tasks=dict(rows=[
            dict(id='task', workspace_id='workspace')]))))
        (self.root / 'protected.txt').write_text('keep')
        probe = REPO / 'tests/probe_humanlayer.py'
        record = self.home / 'probe.json'
        common = [sys.executable, str(probe), 'manual', '--root', str(self.root), '--task-id', 'task',
                  '--record', str(record), '--fixture-only']
        p = subprocess.run(common + ['--stage', 'start', '--protected', 'protected.txt',
                                     '--expected-output', 'expected.txt', '--expected-text', 'done',
                                     '--limits', 'fixture: no model calls'], env=self.env,
                           cwd=self.root, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        saved = self.save()
        self.assertEqual(self.call(dict(operation='resume', target=saved['path'],
                                        authorization=dict(source='user')), 'successor')[0], 0)
        (self.root / 'expected.txt').write_text('done')
        p = subprocess.run(common + ['--stage', 'check', '--checkpoint', saved['path']],
                           env=dict(self.env, HUMANLAYER_SESSION_ID='successor'), cwd=self.root,
                           text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        out = json.loads(p.stdout)
        self.assertEqual(out['evidence_level'], 'fixture-only')
        self.assertTrue(out['checks']['acknowledged'])
        (self.root / 'protected.txt').write_text('changed')
        p = subprocess.run(common + ['--stage', 'check', '--checkpoint', saved['path']],
                           env=dict(self.env, HUMANLAYER_SESSION_ID='successor'), cwd=self.root,
                           text=True, capture_output=True, timeout=30)
        self.assertNotEqual(p.returncode, 0)
