"""Jobs take their dates from a `## Run context` block the runner writes into the prompt, never from the `date` command,
and list vault folders with Glob, never `ls`."""
import datetime
import glob
import os
import re
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scheduler'))
import run_job  # noqa: E402

PARIS = ZoneInfo('Europe/Paris')
RULE = run_job.RUN_CONTEXT_RULE
# a date or ls COMMAND, not the frontmatter key `date` (`date: YYYY-MM-DD`, `date` (today)): `date +%F`, `TZ=<zone> date +%F`, `date "+..."`,
# `date -v-7d`, "with `date`", "from `date`", "run date", `ls ...`, "with one ls"
DATE_OR_LS = re.compile(r'`(TZ=\S+ )?date [+\-"\']|(?<!not )(?<!never )\b(with|from) `date`|(?<!not )(?<!never )\brun `?(date|ls)\b'
                        r'|`ls [^`]|\bwith one `?ls\b')


def shipped(pattern):
    return sorted(glob.glob(os.path.join(ROOT, pattern), recursive=True))


def context(*args, tz=PARIS):
    return run_job.run_context(datetime.datetime(*args, tzinfo=tz))


class RunContextTests(unittest.TestCase):
    def test_a_monday(self):
        c = context(2026, 11, 23, 8, 5)
        self.assertIn('- Now: 2026-11-23 08:05 (23/11/2026 at 08:05), Monday, Europe/Paris', c)
        self.assertIn('- Today: 2026-11-23', c)
        self.assertIn('- Year: 2026', c)
        self.assertIn('- ISO week: 2026-W48, Monday 2026-11-23 to Sunday 2026-11-29', c)
        self.assertIn('- Last complete ISO week: 2026-W47, Monday 2026-11-16 to Sunday 2026-11-22', c)
        self.assertIn('- The week before: 2026-W46, Monday 2026-11-09 to Sunday 2026-11-15', c)
        self.assertIn('- Previous working day: 2026-11-20, Friday', c)
        self.assertIn('- Unix time (epoch seconds, for tools that take one): now 1795417500, today 00:00 1795388400, previous working day 00:00 1795129200', c)
        self.assertIn('previous working day 2026/11/20, today 2026/11/23, tomorrow 2026/11/24, 14 days ago 2026/11/09', c)
        self.assertTrue(c.startswith('## Run context\n'))
        self.assertIn('do not run `date`', c)

    def test_unix_times_follow_the_clock_change(self):
        c = context(2026, 3, 30, 8, 0)  # the clocks moved forward on Sunday 29 March: Friday midnight is 71 hours before Monday's
        self.assertIn('now 1774850400, today 00:00 1774821600, previous working day 00:00 1774566000', c)
        self.assertIn('previous working day 2026/03/27, today 2026/03/30, tomorrow 2026/03/31, 14 days ago 2026/03/16', c)

    def test_calendar_days_cross_month_and_year_ends(self):
        self.assertIn('previous working day 2026/12/31, today 2027/01/01, tomorrow 2027/01/02, 14 days ago 2026/12/18', context(2027, 1, 1, 7, 45))
        self.assertIn('previous working day 2026/11/27, today 2026/11/30, tomorrow 2026/12/01, 14 days ago 2026/11/16', context(2026, 11, 30, 7, 45))

    def test_a_sunday_is_still_in_its_own_iso_week(self):
        c = context(2026, 11, 29, 23, 59)
        self.assertIn('- ISO week: 2026-W48, Monday 2026-11-23 to Sunday 2026-11-29', c)
        self.assertIn('- Last complete ISO week: 2026-W47', c)
        self.assertIn('- Previous working day: 2026-11-27, Friday', c)

    def test_first_of_january_in_iso_week_53(self):
        c = context(2021, 1, 1, 9, 0)  # a Friday that belongs to 2020-W53
        self.assertIn('- Year: 2021', c)
        self.assertIn('- ISO week: 2020-W53, Monday 2020-12-28 to Sunday 2021-01-03', c)
        self.assertIn('- Last complete ISO week: 2020-W52, Monday 2020-12-21 to Sunday 2020-12-27', c)
        self.assertIn('- Previous working day: 2020-12-31, Thursday', c)

    def test_daylight_saving_days_in_paris(self):
        utc = datetime.timezone.utc
        spring = run_job.run_context(datetime.datetime(2026, 3, 29, 1, 30, tzinfo=utc).astimezone(PARIS))
        self.assertIn('- Now: 2026-03-29 03:30 (29/03/2026 at 03:30), Sunday, Europe/Paris', spring)
        autumn = run_job.run_context(datetime.datetime(2026, 10, 25, 1, 30, tzinfo=utc).astimezone(PARIS))
        self.assertIn('- Now: 2026-10-25 02:30 (25/10/2026 at 02:30), Sunday, Europe/Paris', autumn)

    def test_now_in_the_installed_timezone(self):
        when = run_job.now_in('Asia/Tokyo')
        self.assertEqual(str(when.tzinfo), 'Asia/Tokyo')
        self.assertEqual(run_job.now_in('Not/A_Zone').utcoffset(), datetime.timedelta(0), 'an unknown zone falls back to UTC')
        self.assertIn(', UTC\n', run_job.run_context(run_job.now_in('')), 'so does a missing one')


class NoDateOrLsInJobsTests(unittest.TestCase):
    def test_the_pattern_finds_commands_not_the_frontmatter_key(self):
        for text in ('Get it with `date +%F`.', 'with `date "+%d/%m"`', '(on macOS `date -v-7d`)', 'Compute the dates with `date`.',
                     '(real time from `date`)', 'List notes with one `ls` per folder', 'run `ls work/`'):
            self.assertRegex(text, DATE_OR_LS)
        for text in ('`date: YYYY-MM-DD` (today)', 'frontmatter `title`, `date` (today, `YYYY-MM-DD`)', 'the `date` property',
                     'update the frontmatter `date`', '`publish_date` before today', RULE, 'never run `date` or `ls`',
                     'sorted by date', 'the `ls` command is never needed'):
            self.assertNotRegex(text, DATE_OR_LS)

    def test_no_job_prompt_runs_date_or_ls(self):
        prompts = shipped('packs/*/jobs/*/prompt.md.tmpl') + shipped('core/jobs/*/prompt.md.tmpl')
        self.assertGreaterEqual(len(prompts), 10)
        for path in prompts:
            for n, line in enumerate(open(path, encoding='utf-8'), 1):
                with self.subTest(prompt=os.path.relpath(path, ROOT), line=n):
                    self.assertNotRegex(line, DATE_OR_LS)

    def test_jobs_search_the_vault_with_ls_find_and_grep(self):
        for path in shipped('packs/*/jobs/*/prompt.md.tmpl') + shipped('core/jobs/*/prompt.md.tmpl'):
            with self.subTest(prompt=os.path.relpath(path, ROOT)):  # Claude Code 2.1.332 has no Glob or Grep tool; the guard checks the paths
                first = open(path, encoding='utf-8').readline()
                self.assertIn('List and search the vault with the Glob and Grep tools when your tool list has them, otherwise with `ls`, `find` and `grep`, on vault paths only', first)
                self.assertIn('`grep -rl "text" work team "--include=*.md"`', first)  # jobs wrote --include=*.md unquoted until shown the form
        sys.path.insert(0, os.path.join(ROOT, 'scheduler'))
        import guard
        with tempfile.TemporaryDirectory() as vault:
            for cmd in ('grep -rl "text" work team "--include=*.md"', 'find work -name "*.md"'):
                with self.subTest(cmd=cmd):  # the form every prompt shows is one the guard lets through
                    self.assertIsNone(guard.check({'tool_name': 'Bash', 'tool_input': {'command': cmd}, 'cwd': vault}, vault))

    def test_the_search_commands_skills_show_pass_the_guard(self):
        sys.path.insert(0, os.path.join(ROOT, 'scheduler'))
        import guard
        for path in (shipped('core/vault/.claude/skills/*/SKILL.md') + shipped('packs/*/vault/.claude/skills/*/SKILL.md*')
                     + shipped('core/vault/CLAUDE.md.tmpl') + shipped('packs/*/vault/.claude/rules/*') + shipped('packs/*/routines/*.md')
                     + shipped('packs/*/jobs/*/prompt.md.tmpl') + shipped('core/jobs/*/prompt.md.tmpl')):
            for cmd in re.findall(r'`((?:grep|ls|find) [^`]*)`', open(path, encoding='utf-8').read()):
                with self.subTest(path=os.path.relpath(path, ROOT), cmd=cmd):  # a job that follows the skill runs it as written
                    self.assertNotRegex(guard.unquoted(cmd), r'[{}*?\[\]~]')

    def test_every_skill_that_runs_date_says_to_use_the_run_context_first(self):
        found = 0
        for path in shipped('core/vault/.claude/skills/*/SKILL.md') + shipped('packs/*/vault/.claude/skills/*/SKILL.md*'):
            text = open(path, encoding='utf-8').read()
            m = DATE_OR_LS.search(text)
            if not m:
                continue
            found += 1
            with self.subTest(skill=os.path.relpath(path, ROOT)):
                self.assertIn(RULE, text)
                self.assertLess(text.index(RULE), m.start(), 'the rule comes before the first date command')
        self.assertGreaterEqual(found, 10)

    def test_every_date_command_in_skills_and_routines_uses_the_configured_timezone(self):
        found = 0
        for path in (shipped('core/vault/.claude/skills/*/SKILL.md') + shipped('packs/*/vault/.claude/skills/*/SKILL.md*')
                     + shipped('core/vault/CLAUDE.md.tmpl') + shipped('packs/*/vault/.claude/rules/*') + shipped('packs/*/routines/*.md')):
            for m in DATE_OR_LS.finditer(open(path, encoding='utf-8').read()):
                if 'date' not in m.group(0):
                    continue
                found += 1
                with self.subTest(path=os.path.relpath(path, ROOT), command=m.group(0)):  # cloud routines run in UTC
                    self.assertEqual(m.group(1), 'TZ={{ct.timezone}} ', 'write the command as `TZ={{ct.timezone}} date ...`')
        self.assertGreaterEqual(found, 20)

    def test_a_skill_named_by_a_job_prompt_follows_the_rule(self):
        named = 0
        for path in shipped('packs/*/jobs/*/prompt.md.tmpl') + shipped('core/jobs/*/prompt.md.tmpl'):
            for skill in re.findall(r'\.claude/skills/([a-z0-9-]+)/SKILL\.md', open(path, encoding='utf-8').read()):
                files = shipped(f'core/vault/.claude/skills/{skill}/SKILL.md*') + shipped(f'packs/*/vault/.claude/skills/{skill}/SKILL.md*')
                with self.subTest(prompt=os.path.relpath(path, ROOT), skill=skill):
                    self.assertTrue(files, 'the skill exists')
                    for f in files:
                        text = open(f, encoding='utf-8').read()
                        m = DATE_OR_LS.search(text)
                        self.assertTrue(m is None or (RULE in text and text.index(RULE) < m.start()))
                named += 1
        self.assertGreaterEqual(named, 2)


if __name__ == '__main__':
    unittest.main()
