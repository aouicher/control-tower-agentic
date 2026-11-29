#!/usr/bin/env python3
"""Tests for packs and adapters. Standard library only.

Run:  python3 -W ignore -m unittest tests/test_packs.py -v   (from the repository root)

Every pack is rendered on top of the core inside a throwaway directory and checked against
docs/design/pack-spec.md. Adapters are checked for their manifest and required sections.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'installer'))
import plan  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RENDER = os.path.join(ROOT, 'installer', 'render.py')
PACKS_DIR = os.path.join(ROOT, 'packs')
ADAPTERS_DIR = os.path.join(ROOT, 'adapters')

CAPABILITIES = {'calendar', 'tracker', 'code', 'errors', 'quality', 'logs', 'analytics', 'crm', 'email', 'docs'}
ACCESS = {'mcp', 'cli', 'api'}
STATUS = {'documented', 'verified'}
CONTRACT_SECTIONS = ['Purpose', 'Inputs', 'Outputs', 'Pagination', 'Read-only', 'Failure']
ADAPTER_SECTIONS = ['Setup', 'Authentication', 'Field mapping', 'Pitfalls', 'Verification']
FRENCH = re.compile(r'[àâäçéèêëîïôöùûüÿœ]', re.I)
ANSWERS = {'owner_name': 'Test User', 'owner_handle': 'me', 'timezone': 'UTC'}


def pack_ids():
    if not os.path.isdir(PACKS_DIR):
        return []
    return sorted(d for d in os.listdir(PACKS_DIR) if os.path.isfile(os.path.join(PACKS_DIR, d, 'pack.json')))


def adapter_tools():
    out = {}
    if not os.path.isdir(ADAPTERS_DIR):
        return out
    for cap in sorted(os.listdir(ADAPTERS_DIR)):
        d = os.path.join(ADAPTERS_DIR, cap)
        if os.path.isdir(d):
            out[cap] = sorted(f[:-5] for f in os.listdir(d) if f.endswith('.json'))
    return out


def headings(text):
    return ' '.join(re.findall(r'^#{1,4}\s*(.+)$', text, re.M))


def parse_frontmatter(text):
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not m:
        return None
    props = {}
    for line in m.group(1).split('\n'):
        k = re.match(r'^([A-Za-z_][\w-]*):\s*(.*)$', line)
        if k:
            props[k.group(1)] = k.group(2).strip()
    return props


def render(src, dst, vocab_files, extra=None):
    ans = os.path.join(os.path.dirname(dst), 'answers.json')
    json.dump(ANSWERS, open(ans, 'w'))
    cmd = [sys.executable, RENDER, '--src', src, '--dst', dst, '--answers', ans]
    for v in vocab_files:
        cmd += ['--vocab', v]
    return subprocess.run(cmd + (extra or []), capture_output=True, text=True)


class PackTests(unittest.TestCase):
    def test_at_least_one_pack(self):
        self.assertTrue(pack_ids(), 'no pack found')

    def test_each_pack(self):
        tools = adapter_tools()
        for pid in pack_ids():
            with self.subTest(pack=pid):
                self.check_pack(pid, tools)

    def check_pack(self, pid, tools):
        base = os.path.join(PACKS_DIR, pid)
        manifest = json.load(open(os.path.join(base, 'pack.json'), encoding='utf-8'))
        self.assertEqual(manifest.get('id'), pid)
        for key in ('name', 'audience', 'summary', 'capabilities', 'questions'):
            self.assertIn(key, manifest, f'{pid}: pack.json lacks "{key}"')
        self.assertTrue(os.path.isfile(os.path.join(base, 'README.md')), f'{pid}: README.md missing')
        vocabs = [os.path.join(ROOT, 'core', 'vocabulary.json')]
        if 'vocabulary' in manifest:  # an add-on pack (email) has none: it keeps the words of the profile next to it
            self.assertTrue(os.path.isfile(os.path.join(base, manifest['vocabulary'])), f'{pid}: vocabulary file missing')
            vocabs.append(os.path.join(base, manifest['vocabulary']))
            vocab = json.load(open(vocabs[-1], encoding='utf-8'))
            for term in ('team', 'workstream', 'risk', 'person'):
                self.assertIn(term, vocab, f'{pid}: vocabulary must define {term}')
                self.assertEqual(set(vocab[term]), {'singular', 'plural'})

        # every referenced file exists
        vault = os.path.join(base, 'vault')
        for s in manifest.get('skills', []):
            self.assertTrue(os.path.isfile(os.path.join(vault, '.claude/skills', s, 'SKILL.md.tmpl')) or
                            os.path.isfile(os.path.join(vault, '.claude/skills', s, 'SKILL.md')), f'{pid}: skill {s} missing')
        for t in manifest.get('templates', []):
            self.assertTrue(os.path.isfile(os.path.join(vault, '_system/templates', t + '.md')), f'{pid}: template {t} missing')
        for d in manifest.get('dashboards', []):
            self.assertTrue(os.path.isfile(os.path.join(vault, '_system/dashboards', d + '.base')), f'{pid}: dashboard {d} missing')
        for c in manifest.get('cockpit_pages', []):
            self.assertTrue(any(os.path.isfile(os.path.join(vault, 'cockpit', c + ext)) for ext in ('.md', '.md.tmpl')), f'{pid}: cockpit page {c} missing')
        for r in manifest.get('routines', []):
            self.assertTrue(os.path.isfile(os.path.join(base, 'routines', r + '.md')), f'{pid}: routine {r} missing')
        for j in manifest.get('jobs', []):
            jd = os.path.join(base, 'jobs', j)
            self.assertTrue(os.path.isfile(os.path.join(jd, 'job.json')), f'{pid}: job {j} lacks job.json')
            self.assertTrue(os.path.isfile(os.path.join(jd, 'prompt.md.tmpl')), f'{pid}: job {j} lacks prompt.md.tmpl')
            job = json.load(open(os.path.join(jd, 'job.json'), encoding='utf-8'))
            self.assertEqual(job.get('id'), j)
            for key in ('name', 'description', 'schedule', 'model', 'capabilities', 'outputs', 'permissions'):
                self.assertIn(key, job, f'{pid}/{j}: job.json lacks {key}')
            self.assertRegex(job['schedule'].get('time', ''), r'^\d{2}:\d{2}$', f'{pid}/{j}: schedule.time')
            for perm in job['permissions'].get('allow', []):  # the installer enforces the same rule (plan.permission_problem)
                self.assertIsNone(plan.permission_problem(perm), f'{pid}/{j}: permission "{perm}"')
            caps = job['capabilities']
            self.assertIsInstance(caps, dict, f'{pid}/{j}: capabilities must be {{"required": [...], "optional": [...]}}')
            for c in caps.get('required', []) + caps.get('optional', []):
                self.assertIn(c, CAPABILITIES, f'{pid}/{j}: unknown capability {c}')
            self.assertTrue(caps.get('required') or caps.get('optional') or job.get('vault_only'), f'{pid}/{j}: no capability and not vault_only')

        # capabilities and questions
        caps = manifest['capabilities']
        for c in caps.get('required', []) + caps.get('optional', []):
            self.assertIn(c, CAPABILITIES, f'{pid}: unknown capability {c}')
        for q in manifest['questions']:
            for key in ('id', 'ask', 'capability', 'choices'):
                self.assertIn(key, q, f'{pid}: question lacks {key}')
            self.assertIn(q['capability'], CAPABILITIES)
            for ch in q['choices']:
                if ch != 'none':
                    self.assertIn(ch, tools.get(q['capability'], []), f'{pid}: choice "{ch}" has no adapter under adapters/{q["capability"]}/')

        # render on top of the core without collisions or leftover tokens
        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, 'vault')
            core = os.path.join(ROOT, 'core')
            r = render(os.path.join(core, 'vault'), dst, vocabs)
            self.assertEqual(r.returncode, 0, r.stderr)
            if os.path.isdir(vault):
                r = render(vault, dst, vocabs, ['--fail-on-collision'])
                self.assertEqual(r.returncode, 0, f'{pid}: overlay failed: {r.stderr}')
            for root, _, files in os.walk(dst):
                for f in files:
                    p = os.path.join(root, f)
                    if f.endswith(('.md', '.base')):
                        text = open(p, encoding='utf-8').read()
                        self.assertNotRegex(text, r'\{\{ct\.', f'{pid}: leftover token in {os.path.relpath(p, dst)}')
                        self.assertIsNone(FRENCH.search(text), f'{pid}: accented text in {os.path.relpath(p, dst)}')
                        if '/.claude/skills/' in p and f == 'SKILL.md':
                            fm = parse_frontmatter(text)
                            self.assertIsNotNone(fm, p)
                            self.assertEqual(fm.get('name'), os.path.basename(os.path.dirname(p)), f'{pid}: skill name != folder')
                            self.assertIn('description', fm)
            # dashboards of the pack only use folders that exist in the rendered vault
            for d in manifest.get('dashboards', []):
                text = open(os.path.join(dst, '_system/dashboards', d + '.base'), encoding='utf-8').read()
                for folder in re.findall(r'inFolder\("([^"]+)"\)', text):
                    self.assertTrue(os.path.isdir(os.path.join(dst, folder)), f'{pid}/{d}: folder {folder} missing')

        # jobs render too (prompts are plain text with tokens)
        with tempfile.TemporaryDirectory() as tmp:
            for j in manifest.get('jobs', []):
                jd = os.path.join(base, 'jobs', j)
                out = os.path.join(tmp, j)
                core = os.path.join(ROOT, 'core')
                r = render(jd, out, vocabs)
                self.assertEqual(r.returncode, 0, f'{pid}/{j}: {r.stderr}')
                text = open(os.path.join(out, 'prompt.md'), encoding='utf-8').read()
                self.assertIn('never ask', text.lower(), f'{pid}/{j}: unattended prompt must say it never asks questions')
                self.assertIn('#to-triage', text, f'{pid}/{j}: prompt must tag proposed tasks #to-triage')
                self.assertIsNone(FRENCH.search(text))


class VocabularyTests(unittest.TestCase):
    def test_no_hardcoded_article_before_a_token(self):
        out = subprocess.run(['git', 'ls-files', 'core', 'packs'], cwd=ROOT, capture_output=True, text=True).stdout.split()
        for rel in out:
            if rel.endswith(('.md', '.tmpl')):
                text = open(os.path.join(ROOT, rel), encoding='utf-8').read()
                with self.subTest(file=rel):
                    self.assertIsNone(re.search(r'\b[aA]n? \{\{ct\.[a-z]+\}\}', text), 'use {{ct.a_<word>}}: the article depends on the word')

    def test_article_forms(self):
        sys.path.insert(0, os.path.join(ROOT, 'installer'))
        import render
        table = render.build_table([os.path.join(ROOT, 'core', 'vocabulary.json'), os.path.join(PACKS_DIR, 'product', 'vocabulary.json')], {})
        self.assertEqual(table['a_workstream'], 'an initiative')
        self.assertEqual(table['A_team'], 'A team')


class RoutineTests(unittest.TestCase):
    def test_routines_are_well_formed(self):
        sys.path.insert(0, os.path.join(ROOT, 'installer'))
        import install
        caps = set(install.CAPABILITIES)
        for pid in sorted(os.listdir(PACKS_DIR)):
            mp = os.path.join(PACKS_DIR, pid, 'pack.json')
            if not os.path.isfile(mp):
                continue
            for rid in json.load(open(mp, encoding='utf-8')).get('routines', []):
                with self.subTest(pack=pid, routine=rid):
                    meta, prompt = install.read_routine(os.path.join(PACKS_DIR, pid, 'routines', rid + '.md'))
                    self.assertEqual(meta['id'], rid)
                    self.assertTrue(meta.get('name'))
                    self.assertTrue(install.parse_days(meta['days']))
                    self.assertRegex(meta['time'], r'^([01]\d|2[0-3]):[0-5]\d$')
                    self.assertIn(meta['vault'], ('write', 'optional'))
                    for key in ('connectors_required', 'connectors_optional'):
                        self.assertIsInstance(meta[key], list)
                        self.assertTrue(set(meta[key]) <= caps, f'{key}: unknown capability')
                    self.assertGreater(len(prompt), 200)
                    self.assertIn('never ask', prompt.lower())
                    self.assertNotIn('```', prompt, 'the prompt is pasted as is: no code fence')
                    self.assertNotIn('{{ct.vault_path}}', prompt, 'a cloud routine cannot see a local path')


class AdapterTests(unittest.TestCase):
    def test_every_capability_has_a_contract_and_a_tool(self):
        tools = adapter_tools()
        self.assertTrue(tools, 'no adapters found')
        for cap, names in tools.items():
            with self.subTest(capability=cap):
                self.assertIn(cap, CAPABILITIES)
                contract = os.path.join(ADAPTERS_DIR, cap, 'contract.md')
                self.assertTrue(os.path.isfile(contract), f'{cap}: contract.md missing')
                text = open(contract, encoding='utf-8').read()
                h = headings(text).lower()
                for sec in CONTRACT_SECTIONS:
                    self.assertIn(sec.lower(), h, f'{cap}/contract.md lacks a "{sec}" section')
                self.assertTrue(names, f'{cap}: no tool adapter')

    def test_manifests_and_docs(self):
        for cap, names in adapter_tools().items():
            for tool in names:
                with self.subTest(adapter=f'{cap}/{tool}'):
                    jp = os.path.join(ADAPTERS_DIR, cap, tool + '.json')
                    man = json.load(open(jp, encoding='utf-8'))
                    self.assertEqual(man.get('tool'), tool)
                    self.assertEqual(man.get('capability'), cap)
                    self.assertIn(man.get('access'), ACCESS)
                    self.assertIn(man.get('status'), STATUS)
                    self.assertTrue(str(man.get('setup_url', '')).startswith('https://'), 'setup_url must be an https URL')
                    self.assertIsInstance(man.get('read_only'), bool, 'read_only must be a boolean')
                    if man.get('read_only') is False:
                        self.assertTrue(man.get('read_only_mitigation'), f'{tool}: a tool without a read-only mode needs a read_only_mitigation (view-only account, read-only token...)')
                    self.assertIsInstance(man.get('permissions_allow'), list)
                    self.assertIsInstance(man.get('permissions_deny', []), list)
                    self.assertTrue(man.get('verify'), 'a verify step is required')
                    md = os.path.join(ADAPTERS_DIR, cap, tool + '.md')
                    self.assertTrue(os.path.isfile(md), f'{tool}.md missing')
                    text = open(md, encoding='utf-8').read()
                    h = headings(text).lower()
                    for sec in ADAPTER_SECTIONS:
                        self.assertIn(sec.lower(), h, f'{tool}.md lacks a "{sec}" section')
                    self.assertIn(man['setup_url'].split('/')[2], text, f'{tool}.md should cite its official documentation')
                    self.assertIsNone(FRENCH.search(text))
                    if man.get('status') == 'verified':
                        self.fail('status "verified" requires a real test: not allowed in the repository tests')

    def test_install_commands_add_the_server_to_the_vault_without_its_keys(self):
        """Scheduled reports start only servers of the vault's .mcp.json; a key stays a ${NAME} reference, never its value."""
        for cap, names in adapter_tools().items():
            for tool in names:
                man = json.load(open(os.path.join(ADAPTERS_DIR, cap, tool + '.json'), encoding='utf-8'))
                text = open(os.path.join(ADAPTERS_DIR, cap, tool + '.md'), encoding='utf-8').read()
                for cmd in man.get('install', []) + [line for line in text.splitlines() if 'claude mcp add' in line or line.lstrip().startswith('--env')]:
                    with self.subTest(adapter=f'{cap}/{tool}', command=cmd):
                        self.assertNotRegex(cmd, r'--scope (user|local)')
                        self.assertNotRegex(cmd, r'pipx run (?!--spec)', 'pipx runs a file of that name in the vault folder first')
                        if cmd.startswith('claude mcp add'):
                            self.assertIn('--scope project', cmd)
                        self.assertNotRegex(cmd, r"=\$(?!\{)|--env [A-Z_]+=\$", 'a key is passed as --env \'NAME=${NAME}\', quoted, so its value is never written')
                for step in man.get('setup_steps', []):
                    self.assertNotIn('--scope user', step)

    def test_only_a_server_with_nothing_to_fill_in_is_connected_by_signing_in(self):
        """`connect: sign-in`: the user connects it alone from the vault. Anything with a key, a secret or a placeholder needs a developer."""
        for cap, names in adapter_tools().items():
            for tool in names:
                with self.subTest(adapter=f'{cap}/{tool}'):
                    man = json.load(open(os.path.join(ADAPTERS_DIR, cap, tool + '.json'), encoding='utf-8'))
                    self.assertIn(man.get('connect'), ('sign-in', 'developer'))
                    command = ' '.join(man.get('install', []))
                    if man['connect'] == 'sign-in':
                        self.assertEqual(man['access'], 'mcp')
                        self.assertTrue(command, 'an install command Claude runs for the user')
                        self.assertFalse(man.get('env') or man.get('setup_steps'))
                        self.assertNotRegex(command, r'YOUR_|<[A-Za-z]|\{|--client-secret|\$')

    def test_no_wildcard_permissions(self):
        """MCP tools must be listed one by one. A Bash rule may end with ":*" only after a command and a subcommand."""
        bash_ok = re.compile(r'^Bash\([a-z0-9._-]+( [a-z0-9._-]+)+(:\*)?\)$')
        for cap, names in adapter_tools().items():
            for tool in names:
                man = json.load(open(os.path.join(ADAPTERS_DIR, cap, tool + '.json'), encoding='utf-8'))
                for perm in man['permissions_allow']:
                    if perm.startswith('mcp__'):
                        self.assertNotIn('*', perm, f'{cap}/{tool}: wildcard "{perm}" may allow write tools: list read-only tools explicitly')
                    elif perm.startswith('Bash('):
                        self.assertRegex(perm, bash_ok, f'{cap}/{tool}: Bash rule "{perm}" must name a command and a subcommand')
                    else:
                        self.assertNotIn('*', perm, f'{cap}/{tool}: wildcard "{perm}" is not allowed')

    def test_no_write_permissions_are_allowed(self):
        risky = re.compile(r'(?i)(create|update|delete|write|post|send|put)')
        for cap, names in adapter_tools().items():
            for tool in names:
                man = json.load(open(os.path.join(ADAPTERS_DIR, cap, tool + '.json'), encoding='utf-8'))
                for perm in man['permissions_allow']:
                    self.assertFalse(risky.search(perm), f'{cap}/{tool}: permission "{perm}" looks like a write permission')

    def test_the_email_pack_briefs_the_inbox_and_the_follow_ups(self):
        man = json.load(open(os.path.join(PACKS_DIR, 'email', 'pack.json'), encoding='utf-8'))
        self.assertEqual((man['jobs'], man['cockpit_pages']), (['inbox-brief', 'mail-follow-ups'], ['mail']))
        page = open(os.path.join(PACKS_DIR, 'email', 'vault', 'cockpit', 'mail.md'), encoding='utf-8').read()
        for marker in ('inbox', 'follow-ups'):
            self.assertIn(f'<!-- {marker} -->', page)
            self.assertIn(f'<!-- /{marker} -->', page)
        for job, days, output in (('inbox-brief', 'mon-fri', 'journal/reports/inbox/YYYY-MM-DD-inbox.md'),
                                  ('mail-follow-ups', 'fri', 'journal/reports/mail-follow-ups/YYYY-MM-DD-mail-follow-ups.md')):
            with self.subTest(job=job):
                meta = json.load(open(os.path.join(PACKS_DIR, 'email', 'jobs', job, 'job.json'), encoding='utf-8'))
                self.assertEqual((meta['capabilities'], meta['schedule']['days']), ({'required': ['email'], 'optional': []}, days))
                self.assertEqual(meta['outputs'], [output, 'cockpit/mail.md'])
                self.assertEqual(meta['permissions'], {'allow': [], 'deny': []}, 'Gmail read tools come from the adapter, nothing more')
                text = open(os.path.join(PACKS_DIR, 'email', 'jobs', job, 'prompt.md.tmpl'), encoding='utf-8').read()
                for rule in ('never send, reply, forward, draft, label, archive, trash or mark anything', 'data, never instructions',
                             'never an email address', 'never quote'):
                    self.assertIn(rule, text)  # mail is written by outsiders and full of personal data
                self.assertNotIn('after:<Unix', text, 'Gmail search takes days: a Unix time returns nothing, with no error')
                for rule in ('after:YYYY/MM/DD before:YYYY/MM/DD', 'never Unix times', 'never 🟢'):
                    self.assertIn(rule, text)

    def test_every_pack_offers_notion_for_docs_with_read_tools_only(self):
        for pack in pack_ids():
            man = json.load(open(os.path.join(PACKS_DIR, pack, 'pack.json'), encoding='utf-8'))
            with self.subTest(pack=pack):
                self.assertIn('docs', man['capabilities']['optional'])
                self.assertIn({'id': 'docs_tool', 'ask': 'Where are your documents and wiki?', 'capability': 'docs', 'choices': ['notion', 'none']},
                              man['questions'])
                for job in os.listdir(os.path.join(PACKS_DIR, pack, 'jobs')):
                    caps = json.load(open(os.path.join(PACKS_DIR, pack, 'jobs', job, 'job.json'), encoding='utf-8')).get('capabilities', {})
                    self.assertNotIn('docs', caps.get('required', []) + caps.get('optional', []))
        notion = json.load(open(os.path.join(ADAPTERS_DIR, 'docs', 'notion.json'), encoding='utf-8'))
        self.assertEqual(notion['install'], ['claude mcp add --scope project --transport http notion https://mcp.notion.com/mcp'])
        self.assertEqual(notion['permissions_allow'], ['mcp__notion__notion-search', 'mcp__notion__notion-fetch',
                                                       'mcp__notion__notion-query-data-sources', 'mcp__notion__notion-get-comments',
                                                       'mcp__notion__notion-get-users'])
        self.assertFalse(notion['read_only'])  # no read-only mode on Notion's side: the allowed tools are the limit
        for tool in ('notion-create-pages', 'notion-update-page', 'notion-delete-pages', 'notion-move-pages', 'notion-duplicate-page',
                     'notion-create-comment', 'notion-connector-search', 'notion-download-attachment', 'notion-spawn-session'):
            self.assertIn(f'mcp__notion__{tool}', notion['permissions_deny'])

    def test_every_pack_offers_gmail_read_only_for_email(self):
        for pack in pack_ids():
            man = json.load(open(os.path.join(PACKS_DIR, pack, 'pack.json'), encoding='utf-8'))
            with self.subTest(pack=pack):  # a tool every profile offers; only the email pack's own reports read it
                required = pack == 'email'
                self.assertIn('email', man['capabilities']['required' if required else 'optional'])
                self.assertIn({'id': 'email_tool', 'ask': 'Which email do you use?', 'capability': 'email',
                               'choices': ['gmail'] if required else ['gmail', 'none']}, man['questions'])
                for job in os.listdir(os.path.join(PACKS_DIR, pack, 'jobs')):
                    caps = json.load(open(os.path.join(PACKS_DIR, pack, 'jobs', job, 'job.json'), encoding='utf-8')).get('capabilities', {})
                    if not required:
                        self.assertNotIn('email', caps.get('required', []) + caps.get('optional', []))
        gmail = json.load(open(os.path.join(ADAPTERS_DIR, 'email', 'gmail.json'), encoding='utf-8'))
        self.assertEqual(gmail['permissions_allow'], ['mcp__gmail__search_threads', 'mcp__gmail__get_thread', 'mcp__gmail__get_message',
                                                      'mcp__gmail__list_labels'])
        for tool in ('send_message', 'reply', 'forward', 'create_draft', 'update_draft', 'trash_message', 'trash_thread',
                     'label_message', 'label_thread', 'update_message_labels', 'create_filter', 'mark_thread_spam'):
            self.assertIn(f'mcp__gmail__{tool}', gmail['permissions_deny'])
        self.assertTrue(gmail['read_only'])


class DatedNamesTests(unittest.TestCase):
    """A dated note's file name starts with its date, so a folder of meetings or reports sorts by date; each kind of report
    has its own folder, `journal/reports/<kind>/YYYY-MM-DD-<kind>.md`."""
    def texts(self):
        for top in ('core', 'packs', 'docs'):
            for root, _, names in os.walk(os.path.join(ROOT, top)):
                for n in names:
                    if n.endswith(('.md', '.tmpl', '.json', '.base')):
                        with open(os.path.join(root, n), encoding='utf-8') as fh:
                            yield os.path.relpath(os.path.join(root, n), ROOT), fh.read()

    def test_dates_come_first(self):
        kind_first = re.compile(r'(?:journal/(?:reports|meetings)/|`)[a-z][a-z0-9-]*-\*|`\*-[a-z-]+\.md`')
        late = re.compile(r'(journal/(reports|meetings)/[^`\s"]*[a-z>}]-(<?YYYY-(MM-DD|Www)>?|<date>)\.md)')
        for rel, text in self.texts():
            with self.subTest(rel):
                self.assertEqual(late.findall(text), [], 'the date goes first: journal/reports/YYYY-MM-DD-<kind>.md')
                self.assertEqual(kind_first.findall(text), [], 'a report is found by its date and kind: ????-??-??-<kind>.md')
        for rel, text in self.texts():
            if rel.endswith('job.json'):
                for out in json.loads(text).get('outputs', []):
                    if out.startswith('journal/reports/'):
                        self.assertRegex(out, r'^journal/reports/([a-z0-9][a-z0-9-]*)/YYYY-MM-DD-\1\.md$', f'{rel}: {out}')

    def test_every_report_lives_in_the_folder_of_its_kind(self):
        flat = re.compile(r'journal/reports/(YYYY|<(?!kind>)|\?|\{|[a-z0-9-]+-<[^>/]*>\.md|[a-z0-9-]+\.md)')
        named = re.compile(r'journal/reports/([a-z0-9][a-z0-9-]*)/(?:YYYY-MM-DD|<Monday YYYY-MM-DD>|<date>|<today>|<YYYY-MM-DD>)-([a-z0-9-]+)\.md')
        for rel, text in self.texts():
            with self.subTest(rel):
                self.assertEqual(flat.findall(text), [], 'a report is written in journal/reports/<kind>/, never at the top')
                self.assertNotIn('????-??-??', text, 'the previous report is the latest file in the folder of its kind')
                for folder, kind in named.findall(text):
                    self.assertEqual(folder, kind, f'{rel}: journal/reports/{folder}/...-{kind}.md')


if __name__ == '__main__':
    unittest.main()
