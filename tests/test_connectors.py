"""A claude.ai connector recorded with its read tools serves reports on this computer: the kit's reports through a capability
(`"tools": {"email": "connection:<id>"}`) and the user's own reports. Its allow list is the limit, its known tools that act are
denied, and such a report starts without --strict-mcp-config. Temporary folders only; Claude is a fake script."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
sys.path.insert(0, os.path.join(ROOT, 'scheduler'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import configure  # noqa: E402
import guard  # noqa: E402
import install  # noqa: E402
import probe  # noqa: E402
import run_job  # noqa: E402
from plan import InstallError, connection_problem, connector_server, my_job_problems  # noqa: E402
from test_my_jobs import VaultCase  # noqa: E402

CONFIGURE = os.path.join(ROOT, 'installer', 'configure.py')
DOCTOR = os.path.join(ROOT, 'installer', 'doctor.py')
READS = ['mcp__claude_ai_Gmail__get_message', 'mcp__claude_ai_Gmail__get_thread', 'mcp__claude_ai_Gmail__list_labels',
         'mcp__claude_ai_Gmail__search_threads']
GMAIL = {'connector': 'Gmail', 'read_tools': READS}


class ConnectionRecordTests(unittest.TestCase):
    def test_the_server_a_job_sees_for_a_connector(self):
        self.assertEqual(connector_server('Gmail'), 'claude_ai_Gmail')
        self.assertEqual(connector_server('Google Drive'), 'claude_ai_Google_Drive')

    def test_read_tools_are_reads_of_that_connector(self):
        self.assertIsNone(connection_problem('gmail-claude', GMAIL))
        self.assertIsNone(connection_problem('drive', {'connector': 'Google Drive'}), 'without read tools: cloud reports only')
        for tools, why in ((['mcp__claude_ai_Gmail__send_message'], 'acts'), (['mcp__claude_ai_Drive__search_files'], 'not this connector'),
                           (['mcp__gmail__search_threads'], 'a vault server'), (['mcp__claude_ai_Gmail__*'], 'a wildcard'), ([], 'none')):
            with self.subTest(why):
                self.assertIsNotNone(connection_problem('g', {'connector': 'Gmail', 'read_tools': tools}))

    def test_no_server_takes_a_connector_s_name(self):
        self.assertIsNotNone(connection_problem('s', {'server': 'claude_ai_Notes', 'read_tools': ['mcp__claude_ai_Notes__get_note']}),
                             'a server may not take the name of a connector')

    def test_a_report_here_needs_the_read_tools_a_cloud_report_does_not(self):
        conns = {'g': GMAIL, 'drive': {'connector': 'Drive'}}
        mine = lambda runs_on, uses: {'connections': conns, 'my_jobs': {'r': {'skill': 'digest', 'uses': uses, **runs_on}}}
        self.assertEqual(my_job_problems(mine({}, ['g']), []), [])
        self.assertEqual(my_job_problems(mine({'runs_on': 'cloud'}, ['g', 'drive']), []), [])
        self.assertTrue(my_job_problems(mine({}, ['drive']), []), 'a connector with no read tool cannot serve a report here')


class KitReportOnConnectorTests(unittest.TestCase):
    """The email pack's reports, with the email capability served by the user's claude.ai Gmail connector."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = self._tmp.name
        self.vault, self.ct = os.path.join(t, 'vault'), os.path.join(t, 'ct')
        os.makedirs(self.vault)
        self.a = {'owner_name': 'Sam Rivera', 'owner_handle': 'sam', 'timezone': 'UTC', 'vault_path': self.vault, 'ct_home': self.ct,
                  'packs': ['email'], 'scheduler': 'none', 'tools': {'email': 'connection:gmail-claude'},
                  'connections': {'gmail-claude': GMAIL}}

    def tearDown(self):
        self._tmp.cleanup()

    def read(self, *parts):
        with open(os.path.join(*parts), encoding='utf-8') as fh:
            return fh.read()

    def test_the_reports_read_the_connector_and_never_act_on_it(self):
        report = install.install(self.a, log=lambda *x: None)
        self.assertIn('inbox-brief', [j['id'] for j in report['jobs']])
        job = os.path.join(self.ct, 'jobs', 'inbox-brief')
        perms = json.loads(self.read(job, 'settings.json'))['permissions']
        self.assertEqual([r for r in perms['allow'] if r.startswith('mcp__')], sorted(READS), 'only the declared read tools')
        for act in ('send_message', 'trash_thread', 'create_draft', 'list_drafts', 'download_gmail_attachment'):
            self.assertIn(f'mcp__claude_ai_Gmail__{act}', perms['deny'], "the Gmail adapter's tools that act, on the connector")
        self.assertEqual(json.loads(self.read(job, 'mcp.json')), {'mcpServers': {}}, 'no vault server: the connector comes from claude.ai')
        self.assertTrue(guard.uses_connectors(json.loads(self.read(job, 'settings.json'))))
        self.assertIn('search threads (claude_ai_Gmail)', [t for p in report['permissions_summary'] for t in p['mcp_tools']],
                      'the consent summary shows the connector tools')

    def test_the_kit_s_gmail_guide_serves_the_connector(self):
        install.install(self.a, log=lambda *x: None)
        note = self.read(self.vault, '.claude', 'adapters', 'email.md')
        self.assertIn('## Field mapping to the contract', note, "the kit's Gmail guide, not the user's own")
        self.assertIn('mcp__claude_ai_Gmail__<tool>', note)
        self.assertNotIn('email-guide.md', note)
        self.assertIn('claude.ai connector Gmail', self.read(self.vault, 'library', 'setup-next-steps.md'))

    def test_a_connector_of_no_kit_adapter_uses_the_vault_s_guide(self):
        a = dict(self.a, connections={'gmail-claude': {'connector': 'Mailbox', 'read_tools': ['mcp__claude_ai_Mailbox__search_threads']}})
        install.install(a, log=lambda *x: None)
        note = self.read(self.vault, '.claude', 'adapters', 'email.md')
        self.assertIn('your claude.ai connector Mailbox', note)
        self.assertIn('.claude/adapters/email-guide.md', note)
        deny = json.loads(self.read(self.ct, 'jobs', 'inbox-brief', 'settings.json'))['permissions']['deny']
        self.assertFalse([r for r in deny if 'claude_ai' in r], 'no known tool to deny: the allow list alone is the limit')

    def test_a_connector_without_read_tools_serves_no_report_here(self):
        with self.assertRaises(InstallError) as err:
            install.install(dict(self.a, connections={'gmail-claude': {'connector': 'Gmail'}}), dry_run=True, log=lambda *x: None)
        self.assertIn('--read-tools', str(err.exception))


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def test_only_a_job_that_may_call_a_connector_loads_them(self):
        allows = lambda *allow: guard.uses_connectors({'permissions': {'allow': list(allow)}})
        self.assertFalse(allows('Read', 'mcp__gmail__search_threads'))
        self.assertTrue(allows('Read', 'mcp__claude_ai_Gmail__search_threads'))
        self.assertIn('--strict-mcp-config', run_job.build_command('claude', {}, 'p', 'settings.json'))
        cmd = run_job.build_command('claude', {}, 'p', 'settings.json', connectors=True)
        self.assertNotIn('--strict-mcp-config', cmd)
        self.assertEqual(cmd[cmd.index('--permission-mode') + 1], 'dontAsk', 'its allow list is the limit')

    def test_servers_claude_code_would_start_for_the_vault_are_found(self):
        vault, config = os.path.join(self._tmp.name, 'vault'), os.path.join(self._tmp.name, 'claude.json')
        os.makedirs(vault)
        self.assertEqual(guard.local_mcp_keys(vault, config), [], 'no file: nothing set')
        for entry, want in (({'allowedTools': [], 'mcpServers': {}}, []), ({'mcpServers': {'x': {'command': 'x'}}}, ['mcpServers']),
                            ({'enabledMcpjsonServers': ['gmail'], 'enableAllProjectMcpServers': True},
                             ['enableAllProjectMcpServers', 'enabledMcpjsonServers'])):
            with self.subTest(entry=entry):
                with open(config, 'w') as fh:
                    json.dump({'projects': {vault + '/': entry, '/elsewhere': {'mcpServers': {'y': {}}}}}, fh)
                self.assertEqual(guard.local_mcp_keys(vault, config), want)
        with open(config, 'w') as fh:
            fh.write('{')
        self.assertEqual(guard.local_mcp_keys(vault, config), ['(unreadable)'])


class RunnerRefusalTests(unittest.TestCase):
    """A connector job does not run while ~/.claude.json would start MCP servers for the vault."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = self._tmp.name
        self.vault, self.ct, self.home = os.path.join(t, 'vault'), os.path.join(t, 'ct'), os.path.join(t, 'home')
        jd = os.path.join(self.ct, 'jobs', 'mail')
        for d in (self.vault, jd, self.home):
            os.makedirs(d)
        self.fake, self.ran = os.path.join(t, 'fake-claude'), os.path.join(t, 'ran')
        with open(self.fake, 'w') as fh:
            fh.write(f'#!/bin/sh\necho "$@" > {self.ran}\necho \'{{"type": "result", "result": "ok", "is_error": false}}\'\n')
        os.chmod(self.fake, 0o755)
        for name, content in (('install.json', {'vault': self.vault, 'timezone': 'UTC'}), ('jobs/mail/job.json', {'id': 'mail', 'timeout': 30}),
                              ('jobs/mail/settings.json', {'permissions': {'allow': READS, 'deny': []}})):
            with open(os.path.join(self.ct, name), 'w') as fh:
                json.dump(content, fh)
        with open(os.path.join(jd, 'prompt.md'), 'w') as fh:
            fh.write('Unattended job.')

    def tearDown(self):
        self._tmp.cleanup()

    def run_job(self, projects):
        with open(os.path.join(self.home, '.claude.json'), 'w') as fh:
            json.dump({'projects': projects}, fh)
        env = dict(os.environ, HOME=self.home, CT_CLAUDE_BIN=self.fake)
        return subprocess.run([sys.executable, os.path.join(ROOT, 'scheduler', 'run_job.py'), '--job', 'mail', '--ct-home', self.ct],
                              capture_output=True, text=True, env=env)

    def test_a_local_server_of_the_vault_stops_the_job(self):
        r = self.run_job({self.vault: {'mcpServers': {'x': {'command': 'x'}}}})
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertFalse(os.path.exists(self.ran), 'Claude never started')
        with open(os.path.join(self.ct, 'logs', 'mail.log')) as fh:
            self.assertIn('mcpServers', fh.read())

    def test_a_vault_server_no_job_was_given_stops_the_job(self):
        with open(os.path.join(self.vault, '.mcp.json'), 'w') as fh:
            json.dump({'mcpServers': {'gmail': {'type': 'http', 'url': 'https://x.example.com/mcp'}}}, fh)
        r = self.run_job({})
        self.assertEqual(r.returncode, 3, 'whether Claude Code would start it or not (F2c), the job does not run')
        self.assertFalse(os.path.exists(self.ran))
        with open(os.path.join(self.ct, 'jobs', 'mail', 'mcp.json'), 'w') as fh:  # the approved copy, unchanged: it may start
            json.dump({'mcpServers': {'gmail': {'type': 'http', 'url': 'https://x.example.com/mcp'}}}, fh)
        self.assertEqual(self.run_job({}).returncode, 0)

    def test_claude_config_dir_is_where_claude_code_keeps_its_state(self):
        os.environ['CLAUDE_CONFIG_DIR'], cfg = self.home, os.path.join(self.home, '.claude.json')
        self.addCleanup(os.environ.pop, 'CLAUDE_CONFIG_DIR')
        with open(cfg, 'w') as fh:
            json.dump({'projects': {self.vault: {'mcpServers': {'x': {}}}}}, fh)
        self.assertEqual(guard.local_mcp_keys(self.vault), ['mcpServers'])

    def test_without_one_it_runs_and_loads_the_connectors(self):
        r = self.run_job({self.vault: {'allowedTools': []}})
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ran) as fh:
            self.assertNotIn('--strict-mcp-config', fh.read())


class ConfigureTests(VaultCase):
    def probe_connectors(self, seen):
        with open(os.path.join(self.ct, 'probe-connectors.json'), 'w') as fh:
            json.dump(seen, fh)

    def add_gmail(self):
        return self.cli('add-connection', '--id', 'gmail-claude', '--connector', 'Gmail', '--read-tools', *READS, '--accept-access')

    def test_add_connection_needs_the_probe_to_see_the_read_tools(self):
        add = self.add_gmail
        r = add()
        self.assertEqual(r.returncode, 2)
        self.assertIn('probe', r.stderr)
        self.probe_connectors({'Gmail': {'status': 'needs-auth', 'tools': []}})
        self.assertIn('needs-auth', add().stderr)
        self.probe_connectors({'Gmail': {'status': 'connected', 'tools': READS + ['mcp__claude_ai_Gmail__send_message'], 'checked': READS[2]}})
        r = add()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.saved()['connections']['gmail-claude'], GMAIL)

    def test_a_report_here_reads_the_connector(self):
        self.probe_connectors({'Gmail': {'status': 'connected', 'tools': READS, 'checked': READS[2]}})
        self.assertEqual(self.add_gmail().returncode, 0)
        r = self.cli('add-job', '--skill', 'digest', '--uses', 'gmail-claude')
        self.assertEqual(r.returncode, 2, 'a new read of the mailbox needs a yes')
        self.assertIn('search threads (claude_ai_Gmail)', r.stderr)
        r = self.cli('add-job', '--skill', 'digest', '--uses', 'gmail-claude', '--accept-access')
        self.assertEqual(r.returncode, 0, r.stderr)
        st = json.load(open(self.job_file('digest', 'settings.json')))['permissions']
        self.assertTrue(set(READS) <= set(st['allow']))
        self.assertIn('mcp__claude_ai_Gmail__send_message', st['deny'])

    def test_the_read_tools_offered_are_the_connector_s_reads(self):
        self.probe_connectors({'Gmail': {'status': 'connected', 'tools': READS + ['mcp__claude_ai_Gmail__send_message'], 'checked': READS[2]}})
        r = subprocess.run([sys.executable, CONFIGURE, 'choices', '--vault', self.vault, '--kind', 'read-tools', '--connector', 'Gmail'],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(sorted(got['items']), READS)
        self.assertEqual(got['never'], ['mcp__claude_ai_Gmail__send_message'])

    def probe(self, denied=(), result=True, ok=True, call=True, subtype='success'):
        """configure.py probe --connector Gmail with a fake Claude that finds READS and list_drafts with ToolSearch and calls what
        it is allowed unless not `call` (refused when in `denied`; its result an error unless `ok`, and a result message at the end
        unless not `result`, ending as `subtype`); each run's allow list is kept in self.runs."""
        fake, self.runs = os.path.join(self._tmp.name, 'fake-claude'), os.path.join(self._tmp.name, 'runs')
        found = READS + ['mcp__claude_ai_Gmail__list_drafts']
        lines = [{'type': 'system', 'subtype': 'init', 'mcp_servers': [], 'tools': ['Read']},
                 {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': [
                     {'type': 'tool_reference', 'tool_name': t} for t in found]}]}},
                 {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'mcp__claude_ai_Gmail__made_up'}]}}]
        with open(fake, 'w') as fh:
            fh.write(f"""#!{sys.executable}
import json, sys
argv = sys.argv[1:]
perms = json.load(open(argv[argv.index('--settings') + 1]))['permissions']
with open({self.runs!r}, 'a') as fh:
    fh.write(json.dumps({{'perms': perms, 'strict': '--strict-mcp-config' in argv, 'prompt': argv[1]}}) + '\\n')
for line in {lines!r}:
    print(json.dumps(line))
for i, t in enumerate(perms['allow'] if {call!r} else []):
    print(json.dumps({{'type': 'assistant', 'message': {{'content': [{{'type': 'tool_use', 'id': f'u{{i}}', 'name': t, 'input': {{}}}}]}}}}))
    if t not in {list(denied)!r}:
        print(json.dumps({{'type': 'user', 'message': {{'content': [{{'type': 'tool_result', 'tool_use_id': f'u{{i}}', 'is_error': {not ok!r},
                                                         'content': [{{'type': 'text', 'text': 'Insufficient  scope:\\nrequired'}}]}}]}}}}))
if {result!r}:
    print(json.dumps({{'type': 'result', 'subtype': {subtype!r}, 'num_turns': 5, 'permission_denials': [{{'tool_name': t, 'tool_use_id': f'u{{i}}'}} for i, t in enumerate(perms['allow'])
                                                             if t in {list(denied)!r}]}}))
""")
        os.chmod(fake, 0o755)
        return subprocess.run([sys.executable, CONFIGURE, 'probe', '--vault', self.vault, '--connector', 'Gmail'], capture_output=True,
                              text=True, env=dict(os.environ, CT_CLAUDE_BIN=fake, HOME=self._tmp.name))

    def runs_made(self):
        with open(self.runs) as fh:
            return [json.loads(l) for l in fh]

    def test_probe_finds_the_tools_then_calls_one_with_its_rule(self):
        r = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        want = {'status': 'connected', 'tools': sorted(READS + ['mcp__claude_ai_Gmail__list_drafts']), 'checked': READS[2]}
        self.assertEqual(json.loads(r.stdout), {'Gmail': want}, 'only what ToolSearch returned')
        find, call = self.runs_made()
        self.assertEqual((find['perms']['allow'], find['strict'], call['strict']), ([], False, False))
        self.assertIn('claude_ai_Gmail', find['prompt'])
        self.assertEqual(call['perms']['allow'], [READS[2]], "its exact rule only: list_labels, never list_drafts, which the adapter denies")
        self.assertIn('Read', call['perms']['deny'], 'a probe reads no file')

    def test_connected_only_on_proof_that_the_call_ran(self):
        for kw, why in (({'result': False}, 'the run ended without a result message'),
                        ({'ok': False, 'result': False}, 'the run ended without a result message; its call said: Insufficient scope: required'),
                        ({'call': False}, 'the tool was never called'),
                        ({'call': False, 'subtype': 'error_max_turns'}, 'the run reached its 5 turns before the call'),
                        ({'call': False, 'subtype': 'error_during_execution'}, 'the run ended with error_during_execution before the call'),
                        ({'denied': [READS[2]], 'result': False}, 'the tool was called but its result never came back')):
            with self.subTest(why):
                got = json.loads(self.probe(**kw).stdout)['Gmail']
                self.assertEqual((got['status'], got['why']), ('call not checked', why))

    def test_a_failed_call_says_what_the_connector_answered(self):
        got = json.loads(self.probe(ok=False).stdout)['Gmail']
        self.assertEqual((got['status'], got['why']), ('call failed', 'Insufficient scope: required'))
        r = self.add_gmail()
        self.assertEqual(r.returncode, 2)
        self.assertIn('call failed (Insufficient scope: required)', r.stderr)

    def test_a_tool_result_is_read_as_one_printable_line_whatever_its_shape(self):
        for content, text in (('a\x1b[31mred\n', 'a [31mred'), ([{'type': 'text', 'text': None}], 'an error with no text'),
                              (True, 'an error with no text'), (None, 'an error with no text'), ('x' * 400, 'x' * 300)):
            with self.subTest(content=content):
                self.assertEqual(probe.result_text({'content': content}), text)

    def test_the_call_run_can_load_a_deferred_tool(self):
        self.probe()
        call = self.runs_made()[1]
        self.assertIn('ToolSearch', call['prompt'])
        self.assertNotIn('ToolSearch', call['perms']['deny'])

    def test_a_connector_claude_code_refuses_serves_only_cloud_reports(self):
        r = self.probe(denied=[READS[2]])
        self.assertEqual(json.loads(r.stdout)['Gmail']['status'], 'refused by Claude Code')
        r = self.add_gmail()
        self.assertEqual(r.returncode, 2)
        self.assertIn('only reports on claude.ai', r.stderr)

    def test_an_older_probe_never_checked_a_call(self):
        self.probe_connectors({'Gmail': {'status': 'connected', 'tools': READS}})
        self.assertEqual(self.add_gmail().returncode, 2)

    def test_no_probe_while_the_vault_settings_would_widen_it(self):
        os.makedirs(os.path.join(self.vault, '.claude'), exist_ok=True)
        with open(os.path.join(self.vault, '.claude', 'settings.json'), 'w') as fh:
            json.dump({'permissions': {'allow': ['Bash']}}, fh)
        r = self.probe()
        self.assertEqual(r.returncode, 1)
        self.assertIn('settings.json', r.stderr)

    def test_no_probe_while_claude_json_would_start_servers(self):
        with open(os.path.join(self._tmp.name, '.claude.json'), 'w') as fh:
            json.dump({'projects': {self.vault: {'enableAllProjectMcpServers': True}}}, fh)
        self.assertEqual(self.probe().returncode, 2)
        self.assertFalse(os.path.exists(self.runs), 'Claude never started')

    def test_the_setup_check_warns_about_a_connector_reports_cannot_see(self):
        self.probe_connectors({'Gmail': {'status': 'connected', 'tools': READS, 'checked': READS[2]}})
        self.add_gmail()
        self.assertEqual(self.cli('add-job', '--skill', 'digest', '--uses', 'gmail-claude', '--accept-access').returncode, 0)
        doctor = lambda: {i['check']: i for i in json.loads(subprocess.run(
            [sys.executable, DOCTOR, '--vault', self.vault, '--json'], capture_output=True, text=True,
            env=dict(os.environ, HOME=self._tmp.name)).stdout)}
        self.assertEqual(doctor()['connector Gmail']['level'], 'ok')
        for seen in ({}, {'Gmail': {'status': 'needs-auth', 'tools': []}}, {'Gmail': {'status': 'connected', 'tools': READS}},
                     {'Gmail': {'status': 'connected', 'tools': READS[:1], 'checked': READS[0]}},
                     {'Gmail': {'status': 'refused by Claude Code', 'tools': READS, 'checked': READS[2]}},
                     {'Gmail': {'status': 'call failed', 'tools': READS, 'checked': READS[2], 'why': 'Insufficient scope'}}):
            with self.subTest(seen=seen):
                self.probe_connectors(seen)
                self.assertEqual(doctor()['connector Gmail']['level'], 'warn')
        with open(os.path.join(self._tmp.name, '.claude.json'), 'w') as fh:
            json.dump({'projects': {self.vault: {'mcpServers': {'x': {'command': 'x'}}}}}, fh)
        self.assertEqual(doctor()['reports with a claude.ai connector']['level'], 'FAIL')


if __name__ == '__main__':
    unittest.main()
