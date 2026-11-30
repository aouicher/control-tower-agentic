"""Core jobs (core/jobs/<id>/job.json): installed whatever the packs and tools, turned off like any other job. Temporary
folders only; nothing is scheduled."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import install  # noqa: E402
import plan  # noqa: E402
from test_private_packs import answers, private_pack  # noqa: E402

NO_TOOLS = {'code': 'none', 'tracker': 'none', 'errors': 'none', 'calendar': 'none'}
CALENDAR = {'connector': 'Google Calendar', 'read_tools': ['mcp__claude_ai_Google_Calendar__list_events']}


def read_json(path):
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def read_text(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


class TodayJobTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.a = answers(self._tmp.name, ['developer'], tools=dict(NO_TOOLS))

    def tearDown(self):
        self._tmp.cleanup()

    def job_file(self, name):
        return os.path.join(self.a['ct_home'], 'jobs', 'today', name)

    def test_it_is_installed_with_no_tool_chosen(self):
        report = install.install(self.a, log=lambda *x: None)
        self.assertEqual(report['jobs'], [{'id': 'today', 'pack': None, 'days': 'mon-fri', 'time': '08:35'}])
        self.assertNotIn('{{', read_text(self.job_file('prompt.md')))
        allow = read_json(self.job_file('settings.json'))['permissions']['allow']
        self.assertFalse([r for r in allow if r.startswith('mcp__')], 'no calendar chosen: no calendar tool')

    def test_a_calendar_connection_gives_it_its_read_tools(self):
        a = dict(self.a, tools=dict(NO_TOOLS, calendar='connection:cal'), connections={'cal': CALENDAR})
        install.install(a, log=lambda *x: None)
        allow = read_json(self.job_file('settings.json'))['permissions']['allow']
        self.assertEqual([r for r in allow if r.startswith('mcp__')], CALENDAR['read_tools'])

    def test_it_can_be_turned_off(self):
        report = install.install(dict(self.a, jobs={'today': {'enabled': False}}), log=lambda *x: None)
        self.assertEqual(report['jobs'], [])
        self.assertIn({'id': 'today', 'missing': [], 'off': 'disabled'}, report['jobs_skipped'])
        self.assertFalse(os.path.exists(self.job_file('job.json')))

    def test_a_report_of_your_own_cannot_take_its_id(self):
        jobs = {'today': {'days': 'mon', 'time': '07:30'}}
        for runs_on, flag in (('computer', ''), ('cloud', ' --runs-on cloud')):
            with self.subTest(runs_on=runs_on):
                mine = {'today': {'skill': 'digest', 'uses': ['calendar'], 'runs_on': runs_on}}
                self.assertEqual(plan.my_job_problems({'my_jobs': mine, 'jobs': jobs}, install.CAPABILITIES), [
                    '"my_jobs" "today": today is the id of a job every install has: rename your report with configure.py remove-job '
                    f'--id today, then add-job --skill digest --id my-today --days mon --time 07:30 --uses calendar{flag}'])

    def test_a_report_of_your_own_that_ran_the_today_skill_becomes_the_core_job(self):
        self.assertEqual(plan.my_job_problems({'my_jobs': {'today': {'skill': 'today'}}}, install.CAPABILITIES), [
            '"my_jobs" "today": the core job today now runs this skill: configure.py remove-job --id today, then set --job today '
            '--days mon-fri --time 08:00'])

    def test_a_pack_job_cannot_take_its_id(self):
        pd = private_pack(os.path.join(self._tmp.name, 'p'))
        os.rename(os.path.join(pd, 'jobs', 'acme-brief'), os.path.join(pd, 'jobs', 'today'))
        manifest = read_json(os.path.join(pd, 'pack.json'))
        with open(os.path.join(pd, 'pack.json'), 'w', encoding='utf-8') as fh:
            json.dump(dict(manifest, jobs=['today']), fh)
        with self.assertRaises(install.InstallError) as err:
            install.install(answers(self._tmp.name, ['acme-private'], [pd]), dry_run=True, log=lambda *x: None)
        self.assertIn("a pack job may not take a core job's id (today)", str(err.exception))

    def test_a_private_pack_that_leaves_out_its_skill_or_page_turns_it_off(self):
        for left_out in ('.claude/skills/today', 'cockpit/today.md'):
            with self.subTest(left_out=left_out), tempfile.TemporaryDirectory() as tmp:
                pd = private_pack(os.path.join(tmp, 'p'), excludes=[left_out])
                a = answers(tmp, ['acme-private'], [pd])
                report = install.install(a, log=lambda *x: None)
                self.assertEqual([j['id'] for j in report['jobs']], ['acme-brief'])
                path = '.claude/skills/today/SKILL.md' if 'skills' in left_out else left_out
                off = f'your private pack leaves out {path}'
                self.assertIn({'id': 'today', 'missing': [], 'off': off}, report['jobs_skipped'])
                self.assertIn(f'- `today` was not installed: {off}.', read_text(os.path.join(a['vault_path'], 'library', 'setup-next-steps.md')))
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    install.print_report(report, False)
                self.assertIn(f'  skipped today: {off}\n', out.getvalue())

    def test_a_runtime_only_install_has_no_core_job(self):
        os.makedirs(self.a['vault_path'])
        report = install.install(dict(self.a, vault_mode='runtime'), dry_run=True, log=lambda *x: None)
        self.assertNotIn('today', [j['id'] for j in report['jobs'] + report['jobs_skipped']])

    def test_core_jobs_pass_the_pack_job_checks(self):
        for j in plan.CORE_JOB_IDS:
            with self.subTest(job=j):
                plan.check_job('core', os.path.join(plan.CORE_JOBS, j))
        self.assertEqual([j['missing'] for j in plan.core_jobs({}, plan.CorePolicy())], [[]], 'a vault-only job needs no tool')


if __name__ == '__main__':
    unittest.main()
