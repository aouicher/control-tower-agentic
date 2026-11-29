#!/usr/bin/env python3
"""Documentation tests: relative links resolve, docs are English, example answers files install cleanly."""
import glob
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
import install  # noqa: E402

DOCS = [os.path.join(ROOT, f) for f in ('README.md', 'CONTRIBUTING.md', 'SECURITY.md', 'CHANGELOG.md')] + \
    sorted(glob.glob(os.path.join(ROOT, 'docs', '**', '*.md'), recursive=True)) + [os.path.join(ROOT, 'examples', 'README.md')]


class DocTests(unittest.TestCase):
    def test_relative_links_resolve(self):
        for doc in DOCS:
            text = open(doc, encoding='utf-8').read()
            for target in re.findall(r'\]\(([^)\s]+)\)', text):
                if target.startswith(('http', '#', 'mailto:')):
                    continue
                path = os.path.normpath(os.path.join(os.path.dirname(doc), target.split('#')[0]))
                with self.subTest(doc=os.path.relpath(doc, ROOT), link=target):
                    self.assertTrue(os.path.exists(path), f'broken link {target}')

    def test_nothing_tells_the_user_to_edit_the_answers(self):
        # every change goes through /control-tower or /job-permissions (installer/configure.py): never a hand edit
        import glob
        import re
        bad = re.compile(r'edit (your|the) answers|answers file under|add .* to your answers|edit [^.\n]*answers\.json'
                         r'|(list|add|set|put) [^.\n]* in (your|the) answers', re.I)
        files = (glob.glob(os.path.join(ROOT, 'docs', '**', '*.md'), recursive=True) + glob.glob(os.path.join(ROOT, 'installer', '*.py'))
                 + glob.glob(os.path.join(ROOT, 'core', '**', '*.md*'), recursive=True)
                 + glob.glob(os.path.join(ROOT, 'packs', '**', '*.md*'), recursive=True)
                 + glob.glob(os.path.join(ROOT, '.claude', 'skills', '**', '*.md'), recursive=True) + [os.path.join(ROOT, 'README.md')])
        for path in files:
            for n, line in enumerate(open(path, encoding='utf-8'), 1):
                with self.subTest(file=os.path.relpath(path, ROOT), line=n):
                    self.assertIsNone(bad.search(line))

    def test_the_control_tower_hub_skill(self):
        import re
        text = open(os.path.join(ROOT, 'core', 'vault', '.claude', 'skills', 'control-tower', 'SKILL.md'), encoding='utf-8').read()
        m = re.match(r'---\n(.*?)\n---\n', text, re.S)
        self.assertIsNotNone(m)
        self.assertIn('name: control-tower', m.group(1))
        self.assertIn('description:', m.group(1))
        self.assertNotIn('allowed-tools', text)
        for needle in ('doctor.py', 'configure.py show', 'configure.py set', '--dry-run', '--accept-access', '/job-permissions',
                       'configure.py fresh-copy', 'configure.py update', 'never edit', 'uninstall.py', '--schedule-only',
                       '--remove-connections', '--remove-kit'):
            self.assertIn(needle.lower(), text.lower(), f'the hub must mention: {needle}')

    def test_the_hub_shows_what_can_be_done_day_to_day(self):
        import glob
        import re
        text = open(os.path.join(ROOT, 'core', 'vault', '.claude', 'skills', 'control-tower', 'SKILL.md'), encoding='utf-8').read()
        self.assertIn('help', re.match(r'---\n(.*?)\n---\n', text, re.S).group(1), 'the description triggers on help')
        section = re.search(r'\n## Help: what you can do here\n(.*?)(\n## |\Z)', text, re.S)
        self.assertIsNotNone(section)
        for needle in ('.claude/skills', '/today', '/meeting', '/inbox', 'record the decision', 'configure.py show', 'docs/everyday-actions.md',
                       'not on the vault', 'run no vault skill'):
            self.assertIn(needle, section.group(1))
        menu = re.search(r'What would you like to do\?" with the options "([^"]+)"', text)
        self.assertEqual(menu.group(1), 'What can I do here?', 'offered first when the user asks nothing yet')
        page = open(os.path.join(ROOT, 'docs', 'everyday-actions.md'), encoding='utf-8').read()
        self.assertIn('docs/everyday-actions.md', open(os.path.join(ROOT, 'README.md'), encoding='utf-8').read())
        for skill in glob.glob(os.path.join(ROOT, 'core', 'vault', '.claude', 'skills', '*')) + glob.glob(os.path.join(ROOT, 'packs', '*', 'vault', '.claude', 'skills', '*')):
            with self.subTest(skill=os.path.basename(skill)):  # the catalogue lists every command a vault can have
                self.assertIn(f'/{os.path.basename(skill)}', page)

    def test_the_automate_conversation(self):
        import re
        text = open(os.path.join(ROOT, 'core', 'vault', '.claude', 'skills', 'control-tower', 'SKILL.md'), encoding='utf-8').read()
        section = re.search(r'\n## Automate a report\n(.*?)(\n## |\Z)', text, re.S)
        self.assertIsNotNone(section, 'the hub has an "Automate a report" section')
        steps = [int(n) for n in re.findall(r'^(\d+)\. ', section.group(1), re.M)]
        self.assertEqual(steps, list(range(1, len(steps) + 1)), 'its steps are numbered in order')
        order = [section.group(1).index(n) for n in ('configure.py check-skill', 'Try it now?', 'configure.py add-job', 'run_job.py', '/job-permissions')]
        self.assertEqual(order, sorted(order), 'checked, tried, scheduled, run, refusals handed over: in that order')
        self.assertIn('Run context', section.group(1))
        menu = re.search(r'What would you like to do\?"[^.]*', text)
        self.assertIsNotNone(menu)
        self.assertIn('Automate a report', menu.group(0), 'offered in the first question')

    def test_every_configure_command_in_a_skill_exists_with_its_flags(self):
        import re
        import subprocess
        import sys
        skills = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(ROOT, 'core', 'vault', '.claude', 'skills')) for f in fs
                  if f == 'SKILL.md'] + [os.path.join(ROOT, '.claude', 'skills', 'install-control-tower', 'SKILL.md')]
        used, alone = {}, set()  # flags inside a `configure.py <sub> ...` span, and flags in a span of their own (`--runs-on cloud`)
        for path in skills:
            text = open(path, encoding='utf-8').read()
            for span in re.findall(r'`([^`]*configure\.py [^`]*)`', text):
                sub = re.search(r'configure\.py ([a-z][a-z-]*)', span).group(1)
                used.setdefault(sub, set()).update(re.findall(r'(--[a-z][a-z-]*)', span))
            if path.startswith(os.path.join(ROOT, 'core')):  # the install skill also names install.py flags
                alone.update(re.findall(r'`(--[a-z][a-z-]*)', text))
        self.assertIn('add-job', used)
        helps = {}
        for sub, flags in sorted(used.items()):
            with self.subTest(command=sub):
                r = subprocess.run([sys.executable, os.path.join(ROOT, 'installer', 'configure.py'), sub, '--help'],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f'configure.py has no "{sub}" command')
                helps[sub] = r.stdout
                for flag in sorted(flags):
                    self.assertRegex(r.stdout, rf'{flag}\b', f'configure.py {sub} has no {flag}')
        helps['uninstall.py'] = subprocess.run([sys.executable, os.path.join(ROOT, 'installer', 'uninstall.py'), '--help'],
                                               capture_output=True, text=True).stdout  # the hub's other command
        for flag in sorted(alone - {'--help'}):  # a command's own --help, run by the skill
            with self.subTest(flag=flag):
                self.assertTrue(any(re.search(rf'{flag}\b', h) for h in helps.values()), f'no configure.py or uninstall.py command has {flag}')

    def test_a_command_is_never_recorded_without_its_network_answer(self):
        skills = os.path.join(ROOT, 'core', 'vault', '.claude', 'skills')
        lines = [line for name in os.listdir(skills) for line in open(os.path.join(skills, name, 'SKILL.md'), encoding='utf-8')
                 if 'configure.py add-command' in line]
        self.assertTrue(lines)
        for line in lines:
            with self.subTest(line=line[:80]):
                self.assertIn('--host', line)
                self.assertIn('--no-network', line)
        hub = open(os.path.join(skills, 'control-tower', 'SKILL.md'), encoding='utf-8').read()
        for needle in ('configure.py add-server', 'configure.py add-connection', '--command', 'usually for developers'):
            self.assertIn(needle, hub)

    def test_every_question_from_a_list_is_asked_in_pages(self):
        # the question tool shows at most 4 options: a longer list goes through configure.py choices, never by hand
        import glob
        import re
        skills = (glob.glob(os.path.join(ROOT, 'core', 'vault', '.claude', 'skills', '*', 'SKILL.md'))
                  + glob.glob(os.path.join(ROOT, 'packs', '*', 'vault', '.claude', 'skills', '*', 'SKILL.md*'))
                  + glob.glob(os.path.join(ROOT, '.claude', 'skills', '*', 'SKILL.md')))
        for path in skills:
            for n, line in enumerate(open(path, encoding='utf-8'), 1):
                with self.subTest(skill=os.path.relpath(path, ROOT), line=n):
                    m = re.search(r'options? ((?:"[^"]+"(?:,| and| or| /)? ?)+)', line)
                    if m:
                        self.assertLessEqual(len(re.findall(r'"[^"]+"', m.group(1))), 4, 'at most 4 options per question')
                    if re.search(r'multi-select|let me choose', line, re.I):
                        self.assertIn('configure.py choices', line, 'a list is asked through configure.py choices')

    def test_docs_are_english(self):
        for doc in DOCS:
            text = open(doc, encoding='utf-8').read()
            with self.subTest(doc=os.path.relpath(doc, ROOT)):
                self.assertIsNone(re.search(r'[àâçéèêëîïôùûüœ]', text, re.I), 'accented letters found')

    def test_example_answers_install(self):
        for path in sorted(glob.glob(os.path.join(ROOT, 'examples', 'answers', '*.json'))):
            with self.subTest(answers=os.path.basename(path)), tempfile.TemporaryDirectory() as tmp:
                a = json.load(open(path, encoding='utf-8'))
                a['vault_path'] = os.path.join(tmp, 'vault')
                a['ct_home'] = os.path.join(tmp, 'ct')
                report = install.install(a, dry_run=True, log=lambda *x: None)
                self.assertGreater(report['created'], 40)

    def test_acme_notes_have_frontmatter(self):
        for path in glob.glob(os.path.join(ROOT, 'examples', 'acme-notes', '**', '*.md'), recursive=True):
            with self.subTest(note=os.path.relpath(path, ROOT)):
                self.assertTrue(open(path, encoding='utf-8').read().startswith('---\n'))


if __name__ == '__main__':
    unittest.main()
