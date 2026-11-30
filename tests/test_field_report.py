"""Findings from a real install (Claude Code 2.1.332, engineering + product + email packs): one test per finding."""
import glob
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scheduler'))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import guard  # noqa: E402
import install  # noqa: E402
from test_installer import answers_for  # noqa: E402


def text(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def prompts():
    return sorted(glob.glob(os.path.join(ROOT, 'packs/*/jobs/*/prompt.md.tmpl')) + glob.glob(os.path.join(ROOT, 'core/jobs/*/prompt.md.tmpl')))


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = os.path.join(self.tmp.name, 'vault')
        os.makedirs(os.path.join(self.vault, 'journal/reports/prod-incidents'))
        os.makedirs(os.path.join(self.vault, 'library'))
        self.addCleanup(self.tmp.cleanup)

    def bash(self, cmd):
        return guard.check({'tool_name': 'Bash', 'tool_input': {'command': cmd}, 'cwd': self.vault}, self.vault)


class FindInTheVaultTests(GuardCase):
    """1. A job has no Glob or Grep tool: it lists and searches with find, ls and grep, which the guard keeps on the vault."""

    def test_find_by_date_is_allowed_on_vault_paths_only(self):
        for cmd in ('find journal/reports/prod-incidents -name "*.md" -newer library/services.md', 'find journal -type f -mtime -7 -maxdepth 2',
                    'find work -name "*.md" -newer journal/reports/debt/2026-11-20-debt.md'):
            with self.subTest(allowed=cmd):
                self.assertIsNone(self.bash(cmd))
        for cmd in ('find work -newer /etc/passwd', 'find work -newer ../outside.md', 'find work -newer .env',
                    'find work -name "*.md" -exec cat {} ;', 'find work -delete', 'find work -fprint x.md', 'find work -name "*.md" | head'):
            with self.subTest(refused=cmd):
                self.assertIsNotNone(self.bash(cmd))

    def test_prompts_say_to_use_glob_and_grep_when_the_job_has_them_else_the_shell_forms(self):
        for path in prompts():
            first = open(path, encoding='utf-8').readline()
            with self.subTest(prompt=os.path.relpath(path, ROOT)):
                self.assertIn('with the Glob and Grep tools when your tool list has them, otherwise with `ls`, `find` and `grep`', first)
                self.assertIn('`find journal/reports/debt -name "*.md" -newer library/services.md`', first)
                self.assertIn('`find` takes only `-name`, `-type`, `-newer`, `-mtime`, `-maxdepth`', first)
        for cmd in ('grep -rl "text" work team "--include=*.md"', 'find work -name "*.md"', 'find journal/reports/debt -name "*.md" -newer library/services.md'):
            self.assertIsNone(self.bash(cmd), 'the form every prompt shows is one the guard lets through')

    def test_no_prompt_tells_a_job_to_use_a_tool_it_may_not_have_without_the_fallback(self):
        for rel in ('packs/engineering/jobs/weekly-digest/prompt.md.tmpl',):
            self.assertNotRegex(text(rel), r'with the Glob tool')
            self.assertIn('or else with `find work/workstreams -name "*.md"`', text(rel))


class EnvPrefixTests(GuardCase):
    """2. `env VAR=x cmd` never matches the rule `VAR=x cmd`: say so, and tell every prompt to write the rule as it is."""

    def test_env_before_a_variable_prefix_is_refused_with_the_right_form(self):
        self.assertIn('never `env VAR=x cmd`', self.bash('/usr/bin/env TWG_AGENT_DEFAULTS=1 twg jira x'))
        reason = self.bash('env TWG_AGENT_DEFAULTS=1 twg jira workitem query --jql "status = Done"')
        self.assertIn('never `env VAR=x cmd`', reason)
        self.assertIsNone(self.bash('TWG_AGENT_DEFAULTS=1 twg jira workitem query --jql "status = Done"'))
        self.assertIsNotNone(self.bash('env'), 'a bare env still dumps the environment')
        self.assertIsNone(self.bash('envsubst'), 'only the env command is concerned')

    def test_a_wrapper_in_front_of_a_search_command_is_refused(self):
        for cmd in ('env grep -r KEY /Users', 'env -i grep -r KEY /Users', 'FOO=1 env BAR=2 grep x /Users', 'nice grep -r x /Users',
                    'timeout 5 grep -r x /Users', 'nohup grep -r x /Users', 'time grep -r x /Users', 'command grep -r x /Users', 'xargs ls'):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(self.bash(cmd))
        self.assertIsNone(self.bash('time git log -1'), 'a wrapper before a command that is no search is left to the permission rules')

    def test_every_prompt_says_to_write_an_allowed_command_exactly_as_its_rule(self):
        for path in prompts():
            with self.subTest(prompt=os.path.relpath(path, ROOT)):
                self.assertIn('written exactly as their rule is (a variable prefix stays first, never behind `env`; no pipe, no redirection)',
                              open(path, encoding='utf-8').readline())


class NeverReadClaudeFolderTests(GuardCase):
    """3. A long output is saved under ~/.claude by Claude Code: keep outputs short, never run a command on that folder."""

    def test_a_command_on_the_saved_output_is_refused(self):
        home = os.path.expanduser('~/.claude/projects/-x/abc/tool-results/out.txt')
        for cmd in (f'wc -l {home}', f'head -50 {home}', f'cat {home}'):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(self.bash(cmd))

    def test_every_prompt_keeps_outputs_short_and_never_reads_the_claude_folder(self):
        for path in prompts():
            with self.subTest(prompt=os.path.relpath(path, ROOT)):
                self.assertIn('never anything under `~/.claude`: keep every tool output short (a limit, `--fields`, one source at a time)',
                              open(path, encoding='utf-8').readline())


class MailPagingTests(unittest.TestCase):
    """4. 40 threads read out of 550 are not the inbox: page to the end, and say "at least N" until then."""

    def test_mail_follow_ups_pages_to_the_end(self):
        prompt = text('packs/email/jobs/mail-follow-ups/prompt.md.tmpl')
        self.assertNotRegex(prompt, r'at most 40')
        self.assertIn('`pageToken`', prompt)
        self.assertIn('every page', prompt)
        self.assertRegex(prompt, r'Write "at least N" for any count[^.]*as long as paging has not reached the end')
        self.assertIn('-from:noreply', prompt)
        self.assertIn('pageToken', text('adapters/email/gmail.md'))


class MailRepliesTests(unittest.TestCase):
    """6. `search_threads` returns only the messages its query matches: with `in:inbox` your replies are not there,
    so "who wrote last" must come from the whole thread, and a thread already reported is reopened before it is kept."""

    MAIL_JOBS = ('packs/email/jobs/inbox-brief/prompt.md.tmpl', 'packs/email/jobs/mail-follow-ups/prompt.md.tmpl')

    def test_mail_jobs_decide_who_wrote_last_from_the_whole_thread(self):
        for rel in self.MAIL_JOBS:
            with self.subTest(prompt=rel):
                prompt = text(rel)
                self.assertIn('hides your replies', prompt)
                self.assertIn('`get_thread` and `messageFormat: METADATA_ONLY`', prompt)
                self.assertIn('never from the search result', prompt)
                self.assertIn('never fall back to the full text', prompt)
                self.assertNotIn('Open only the threads you keep', prompt)

    def test_mail_follow_ups_caps_the_threads_it_opens_and_says_so(self):
        prompt = text('packs/email/jobs/mail-follow-ups/prompt.md.tmpl')
        self.assertIn('at most 60 threads in all', prompt)
        self.assertIn('latest message in the whole thread', prompt)
        self.assertRegex(prompt, r'Coverage[^\n]*opened and kept per query')

    def test_inbox_brief_leaves_out_answered_threads_and_reopens_carried_over_ones(self):
        prompt = text('packs/email/jobs/inbox-brief/prompt.md.tmpl')
        self.assertIn('Leave out a thread whose latest message is yours', prompt)
        self.assertIn('never carried over without being reopened', prompt)
        self.assertRegex(prompt, r'Coverage[^\n]*threads opened, threads left out as answered by you')

    def test_the_gmail_guide_warns_that_search_hides_the_other_side(self):
        guide = text('adapters/email/gmail.md')
        self.assertIn('only the messages the query matches', guide)
        self.assertIn('METADATA_ONLY', guide)


class RepositoriesTests(unittest.TestCase):
    """5. The repositories to follow are a list given at setup, in library/services.md, read by weekly-digest and debt-review."""

    def install(self, **extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = dict(answers_for(tmp.name, ['engineering']), **extra)
        install.install(a, log=lambda *x: None)
        return a, open(os.path.join(a['vault_path'], 'library', 'services.md'), encoding='utf-8').read()

    def test_the_answers_fill_the_repositories_table_and_services_have_a_repository_column(self):
        _, note = self.install(repositories=['acme/monolith', 'acme/payments-service'])
        self.assertIn('## 📦 Repositories', note)
        self.assertIn('| `acme/monolith` | | |\n| `acme/payments-service` | | |', note)
        self.assertRegex(note, r'\| Service \| Repository \| Squad \|')
        self.assertNotIn('{{ct.', note)

    def test_without_answers_the_table_is_empty_so_the_jobs_say_no_repository_is_listed(self):
        _, note = self.install()
        self.assertIn('| Repository | Service | Notes |\n|---|---|---|\n\n\n## 🧭', note)
        self.assertNotIn('<owner/repo>` | `<service>', note)

    def test_a_bad_repository_name_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for bad in (['no-owner'], ['a/b/c'], ['../..'], ['-x/y'], ['a/b', 'a/b'], '', ['../..'], ['-x/y'], ['a/b', 'a/b'], '', ['a/b; rm -rf'], 'a/b', [1], ['a/b'] * 101):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(install.InstallError, 'answers: "repositories" must be a list'):
                    install.validate(install.merged_answers(dict(answers_for(tmp.name, ['engineering']), repositories=bad)))

    def test_the_jobs_read_the_table_and_never_guess_a_repository(self):
        for rel in ('packs/engineering/jobs/weekly-digest/prompt.md.tmpl', 'packs/engineering/jobs/debt-review/prompt.md.tmpl'):
            with self.subTest(rel):
                self.assertIn('## 📦 Repositories', text(rel))
                self.assertIn('no repository listed in library/services.md', text(rel))
        self.assertIn('## 📦 Repositories', text('packs/engineering/vault/.claude/skills/weekly-digest/SKILL.md.tmpl'))
        self.assertIn('`repositories`', text('.claude/skills/install-control-tower/SKILL.md'))


class DebtAreaNoteTests(GuardCase):
    """6. debt-review looks for an existing area note on debt before creating one."""

    def test_the_prompt_searches_before_creating_and_its_commands_pass_the_guard(self):
        prompt = text('packs/engineering/jobs/debt-review/prompt.md.tmpl')
        step = next(line for line in prompt.splitlines() if line.startswith('6. '))
        self.assertLess(step.index('Look for it before creating anything'), step.index('create it from'))
        cmds = re.findall(r'`((?:grep|find) [^`]*)`', step)
        self.assertEqual(len(cmds), 3, cmds)
        os.makedirs(os.path.join(self.vault, 'work/areas'))
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.bash(cmd))
        self.assertIn('work/areas/technical-debt.md', step, 'created only when none exists')

    def test_the_search_finds_an_existing_note_named_tech_debt_or_titled_dette(self):
        step = next(line for line in text('packs/engineering/jobs/debt-review/prompt.md.tmpl').splitlines() if line.startswith('6. '))
        grep, *finds = (shlex.split(c) for c in re.findall(r'`((?:grep|find) [^`]*)`', step))
        os.makedirs(os.path.join(self.vault, 'work/areas'))
        for name, title in (('tech-debt.md', 'Tech debt'), ('qualite.md', 'Dette technique'), ('other.md', 'Payments')):
            with open(os.path.join(self.vault, 'work/areas', name), 'w', encoding='utf-8') as fh:
                fh.write(f'---\ntitle: "{title}"\ntype: area\n---\n')
        run = lambda cmd: subprocess.run(cmd, cwd=self.vault, capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(run(grep)), ['work/areas/qualite.md', 'work/areas/tech-debt.md'])
        self.assertEqual(run(finds[0]), ['work/areas/tech-debt.md'])


class ProductIndicatorsTests(unittest.TestCase):
    """7. A native note of indicators, read by product-weekly and feedback-digest, with the method."""

    def test_the_product_pack_installs_the_note_and_the_jobs_and_skill_read_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = answers_for(tmp, ['product'])
            install.install(a, log=lambda *x: None)
            note = open(os.path.join(a['vault_path'], 'library', 'product-indicators.md'), encoding='utf-8').read()
            rules = open(os.path.join(a['vault_path'], '.claude/rules/product.md'), encoding='utf-8').read()
        for needle in ('Dashboard (optional)', 'Monday to Friday', 'once per week', 'never the sum of daily uniques', '`chartId`'):
            self.assertIn(needle, note)
        self.assertIn('library/product-indicators.md', rules)
        for rel in ('packs/product/jobs/product-weekly/prompt.md.tmpl', 'packs/product/jobs/feedback-digest/prompt.md.tmpl',
                    'packs/product/vault/.claude/skills/product-weekly/SKILL.md.tmpl'):
            with self.subTest(rel):
                self.assertIn('`library/product-indicators.md`', text(rel))
                self.assertIn('no `chartId`', text(rel))
        self.assertIn('never pass a saved chart\'s `chartId`', text('adapters/analytics/amplitude.md'))


if __name__ == '__main__':
    unittest.main()
