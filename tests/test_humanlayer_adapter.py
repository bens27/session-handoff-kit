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
        self.host = self.home / 'host.json'
        self.fake = self.home / 'humanlayer'
        self.fake.write_text('#!' + sys.executable + '\nimport json,sys\nfrom pathlib import Path\n'
                             'data=json.loads(Path(__file__).with_name("host.json").read_text())\n'
                             'print(json.dumps(data[sys.argv[3]]))\n')
        self.fake.chmod(0o700)
        self.env['PATH'] = str(self.home) + os.pathsep + self.env['PATH']

    def row(self, session, **extra):
        return dict(id=session, task_id='task', host_id='host', working_directory=str(self.root),
                    coding_agent='codelayer', provider='codex', status='running', **extra)

    def call(self, request, session='source'):
        self.host.write_text(json.dumps(dict(sessions=dict(rows=self.rows), tasks=dict(rows=[
            dict(id='task', workspace_id='workspace', default_working_directory=str(self.root))]))))
        env = dict(self.env)
        if session is None:
            env.pop('HUMANLAYER_SESSION_ID', None)
        else:
            env['HUMANLAYER_SESSION_ID'] = session
        p = subprocess.run([sys.executable, '-B', str(ADAPTER), 'dispatch', '--root', str(self.root),
                            '--task-id', 'task', '--input', '-'], input=json.dumps(request),
                           cwd=self.root, env=env, text=True, capture_output=True, timeout=30)
        self.assertTrue(p.stdout.strip(), p.stderr)
        return p.returncode, json.loads(p.stdout)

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
