#!/usr/bin/env python3
"""Health check of a control tower installation. Read-only. Standard library only.

    python3 installer/doctor.py --vault ~/my-vault --ct-home ~/.control-tower [--json]

Prints one line per check (ok / warn / FAIL) and exits with 1 when something failed.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import install  # noqa: E402
import scheduling  # noqa: E402
from plan import CONNECTORS_PROBE, REPO, CorePolicy, core_files, guard_rules, guide_needed, jload, local_connection, mcp_file_findings, our_shortcut, skill_problem, tool_connection, vault_settings_findings  # noqa: E402

LAYOUT = ['_inbox', 'cockpit', 'work/projects', 'work/areas', 'work/workstreams', 'work/decisions', 'work/risks', 'team',
          'journal/daily', 'journal/meetings', 'journal/reports', 'library', '_system/templates', '_system/dashboards',
          '_system/tools', '_system/archive', '_system/attachments', '.claude/skills']
CORE_SKILLS = ['today', 'weekly-review', 'meeting', 'research', 'time-review', 'inbox', 'job-permissions']


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, name, detail=''):
        self.items.append({'level': level, 'check': name, 'detail': detail})

    @property
    def failed(self):
        return any(i['level'] == 'FAIL' for i in self.items)


def frontmatter(text):
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not m:
        return None
    props = {}
    for line in m.group(1).split('\n'):
        k = re.match(r'^([A-Za-z_][\w-]*):\s*(.*)$', line)
        if k:
            props[k.group(1)] = k.group(2).strip()
    return props


def read(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def safe_answers(vault):
    """The answers, with `connections`, `tools` and `my_jobs` objects (of objects) even when edited by hand into something else."""
    a = jload(os.path.join(vault, '.control-tower', 'answers.json'), {})
    a = a if isinstance(a, dict) else {}
    obj = lambda k: a.get(k) if isinstance(a.get(k), dict) else {}
    return {**a, 'tools': obj('tools'), 'connections': {k: v for k, v in obj('connections').items() if isinstance(v, dict)},
            'my_jobs': {k: v for k, v in obj('my_jobs').items() if isinstance(v, dict)}}


def check_connectors(r, vault, ct_home, answers):
    """The claude.ai connectors reports on this computer use: seen connected with their read tools by the latest probe."""
    used = {tool_connection(answers, c) for c in answers['tools']}
    used |= {u for cfg in answers['my_jobs'].values() if cfg.get('runs_on') != 'cloud' for u in cfg.get('uses') or [] if isinstance(u, str)}
    seen = jload(os.path.join(ct_home, CONNECTORS_PROBE), {})
    for cid, e in sorted(answers['connections'].items()):
        if cid not in used or 'connector' not in e or not local_connection(e):
            continue
        name, got = e['connector'], seen.get(e['connector']) or {}
        again = f'configure.py probe --vault {vault} --connector "{name}"'
        missing = sorted(set(e['read_tools']) - set(got.get('tools') or []))
        why = f" ({got['why']})" if got.get('why') else ''
        if not got or not got.get('checked') or got.get('status') == 'call not checked':
            r.add('warn', f'connector {name}', f'not checked{why}: reports may not be able to call it; run {again}')
        elif got.get('status') == 'refused by Claude Code':
            r.add('warn', f'connector {name}', 'Claude Code refuses its tools in reports on this computer, even with their rule: use it in '
                  f'reports on claude.ai instead, or run {again} after a Claude Code update')
        elif got.get('status') != 'connected' or missing:
            r.add('warn', f'connector {name}', f'seen as {got.get("status")}{why}' + (f', without {", ".join(missing)}' if missing else '')
                  + f': reports cannot read it; connect it on claude.ai (Settings > Connectors) or fix what it says, then run {again}')
        else:
            r.add('ok', f'connector {name}', f'reports on this computer read it with {", ".join(e["read_tools"])}')


def check(vault, ct_home, claude_bin='claude'):
    r = Report()
    vault = os.path.abspath(os.path.expanduser(vault))
    ct_home = os.path.abspath(os.path.expanduser(ct_home))
    r.add('ok' if sys.version_info >= (3, 9) else 'FAIL', 'python >= 3.9', sys.version.split()[0])
    r.add('ok' if shutil.which(claude_bin) else 'warn', 'claude CLI on PATH', claude_bin if shutil.which(claude_bin) else 'not found: install Claude Code')
    r.add('ok' if shutil.which('git') else 'warn', 'git on PATH')
    if not os.path.isdir(vault):
        r.add('FAIL', 'vault folder', f'{vault} does not exist')
        return r
    answers = safe_answers(vault)
    mp = os.path.join(vault, '.control-tower', 'manifest.json')
    manifest = json.loads(read(mp)) if os.path.isfile(mp) else None  # read once, used below
    if (manifest or {}).get('vault_mode') == 'runtime':
        # runtime-only install: the vault is the user's own layout, only the runtime is checked
        r.add('ok', 'vault (runtime-only install)', 'vault layout, notes and skills are yours: not checked')
        return check_runtime(r, vault, ct_home)
    # same rule as the installer (plan.CorePolicy): a core path is only expected when a private pack did not exclude it
    policy = CorePolicy.from_json(manifest)
    shipped = core_files(REPO)
    expected_dir = lambda d: any(f.startswith(d + '/') and not policy.excluded(f) for f in shipped)
    missing = [d for d in LAYOUT if expected_dir(d) and not os.path.isdir(os.path.join(vault, d))]
    r.add('ok' if not missing else 'FAIL', 'vault folder layout', ', '.join(missing) or 'all expected folders present')
    if not policy.excluded('CLAUDE.md'):
        r.add('ok' if os.path.isfile(os.path.join(vault, 'CLAUDE.md')) else 'FAIL', 'CLAUDE.md at the vault root')
    # notes: frontmatter and leftover tokens
    bad_fm, tokens, unquoted, count = [], [], [], 0
    for root, dirs, files in os.walk(vault):
        # notes only: skip dot-folders (Obsidian ignores them; a runtime folder may live there) except the vault's .claude
        dirs[:] = [d for d in dirs if d not in ('_attachments',) and (not d.startswith('.') or d == '.claude')]
        for f in files:
            if not f.endswith(('.md', '.base')):
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, vault)
            if rel.startswith('_system/templates') and False:
                continue
            text = read(p)
            if re.search(r'\{\{ct\.', text):
                tokens.append(rel)
            if f.endswith('.md') and not rel.startswith(('.claude/skills', '.claude/adapters', '.claude/rules')) and rel != 'CLAUDE.md':
                count += 1
                fm = frontmatter(text)
                if fm is None:
                    bad_fm.append(rel)
                else:
                    for k, v in fm.items():
                        if v and not v.startswith(('"', "'", '[', '{', '|', '>', '{{')) and re.search(r':\s|\s#', v):
                            unquoted.append(f'{rel}: {k}')
    r.add('ok' if not tokens else 'FAIL', 'no leftover {{ct.*}} token', ', '.join(tokens[:5]))
    r.add('ok' if not bad_fm else 'warn', f'frontmatter present ({count} notes)', ', '.join(bad_fm[:5]))
    r.add('ok' if not unquoted else 'warn', 'frontmatter values quoted when needed', ', '.join(unquoted[:5]))
    # skills
    sk_dir = os.path.join(vault, '.claude', 'skills')
    skills = sorted(os.listdir(sk_dir)) if os.path.isdir(sk_dir) else []
    bad = []
    for s in skills:
        p = os.path.join(sk_dir, s, 'SKILL.md')
        if not os.path.isfile(p):
            bad.append(f'{s}: no SKILL.md')
            continue
        fm = frontmatter(read(p)) or {}
        if fm.get('name') != s or 'description' not in fm:
            bad.append(f'{s}: name/description')
    needed = {s for s in CORE_SKILLS if not policy.excluded(f'.claude/skills/{s}/SKILL.md')}
    r.add('ok' if not bad and needed <= set(skills) else 'FAIL', f'vault skills ({len(skills)})', ', '.join(bad) or ', '.join(skills))
    # manifest
    if manifest:
        changed = 0
        for rel, sha in manifest.get('files', {}).items():
            p = os.path.join(vault, rel)
            if os.path.isfile(p) and sha and hashlib.sha256(open(p, 'rb').read()).hexdigest() != sha:
                changed += 1
        r.add('ok', 'install manifest', f"packs: {', '.join(manifest.get('packs', []))}; {changed} installed file(s) edited since install (normal)")
    else:
        r.add('warn', 'install manifest', 'not found: this vault was not created by the installer')
    # adapters
    if manifest:
        for cap, tool in (manifest.get('tools') or {}).items():
            if tool != 'none':
                ok = os.path.isfile(os.path.join(vault, '.claude', 'adapters', f'{cap}.md'))
                r.add('ok' if ok else 'FAIL', f'adapter note {cap} ({tool})',
                      'installed; the connection itself is not checked: follow library/setup-next-steps.md' if ok else 'missing')
            if tool_connection(manifest, cap) and guide_needed(REPO, answers, cap) and not os.path.isfile(os.path.join(vault, '.claude', 'adapters', f'{cap}-guide.md')):
                r.add('warn', f'{cap} guide', f'.claude/adapters/{cap}-guide.md is missing: reports that need {cap} will not know how to '
                      'query your connection. In Claude, in this vault, say: connect a tool for ' + cap)
    shortcut, unedited = our_shortcut(ct_home)
    if unedited:
        r.add('ok', '/control-tower everywhere', f'{shortcut} gives this control tower\'s /control-tower in any folder')
    elif jload(os.path.join(vault, '.control-tower', 'answers.json'), {}).get('everywhere'):
        r.add('warn', '/control-tower everywhere', 'asked for, but the personal /control-tower is not this control tower\'s (another skill '
              'of that name, or an edited copy, is kept): it works in the vault session only')
    # obsidian
    obs = os.path.join(vault, '.obsidian')
    if os.path.isdir(obs):
        cp = os.path.join(obs, 'community-plugins.json')
        plugins = json.loads(read(cp)) if os.path.isfile(cp) else []
        r.add('ok' if 'obsidian-tasks-plugin' in plugins else 'warn', 'Obsidian Tasks plugin enabled', 'install it from Community plugins' if 'obsidian-tasks-plugin' not in plugins else '')
        core = os.path.join(obs, 'core-plugins.json')
        if os.path.isfile(core):
            c = json.loads(read(core))
            r.add('ok' if (c.get('bases') is True if isinstance(c, dict) else 'bases' in c) else 'warn', 'Obsidian Bases core plugin enabled')
    else:
        r.add('warn', 'Obsidian configuration', 'open the vault once in Obsidian to create .obsidian/')
    return check_runtime(r, vault, ct_home)


def check_runtime(r, vault, ct_home):
    """Runtime folder, jobs, settings and schedule."""
    if not os.path.isdir(ct_home):
        r.add('warn', 'runtime folder', f'{ct_home} not found (no jobs installed)')
        return r
    for f in ('install.json', 'bin/run_job.py', 'bin/guard.py'):
        r.add('ok' if os.path.isfile(os.path.join(ct_home, f)) else 'FAIL', f'runtime file {f}')
    jobs_dir, sandboxed, connector_jobs = os.path.join(ct_home, 'jobs'), [], []
    for j in sorted(os.listdir(jobs_dir)) if os.path.isdir(jobs_dir) else []:
        jd = os.path.join(jobs_dir, j)
        need = [f for f in ('prompt.md', 'job.json', 'settings.json') if not os.path.isfile(os.path.join(jd, f))]
        if need:
            r.add('FAIL', f'job {j}', 'missing ' + ', '.join(need))
            continue
        try:
            st = json.loads(read(os.path.join(jd, 'settings.json')))
            guard = bool(st.get('hooks', {}).get('PreToolUse'))
            commands = any(str(a).strip().startswith('Bash(') for a in st['permissions']['allow'])
            if commands and not (st.get('sandbox') or {}).get('enabled'):
                r.add('FAIL', f'job {j}', 'runs commands without the sandbox: update the kit to refresh its settings')
                continue
            if commands:
                sandboxed.append(j)
            if guard_rules.uses_connectors(st):
                connector_jobs.append(j)  # it loads claude.ai connectors, and whatever ~/.claude.json starts for the vault
            writes = [a for a in st['permissions']['allow'] if a.startswith(('Write', 'Edit(')) or a in ('Write', 'Edit', 'Bash')]
            ok_scope = bool(writes) and all(a.startswith('Edit(/' + vault + '/') for a in writes)
            r.add('ok' if guard and ok_scope else 'FAIL', f'job {j}', 'guard hook and vault-scoped writes' if guard and ok_scope
                  else 'missing guard hook, or write permission missing or not scoped to the vault (re-run the installer)')
        except (ValueError, KeyError):
            r.add('FAIL', f'job {j}', 'settings.json is not valid')
    local = guard_rules.connector_launch_problems(vault, jobs_dir) if connector_jobs else []
    if local:
        r.add('FAIL', 'reports with a claude.ai connector', f'{", ".join(connector_jobs)} would also start MCP servers that are not approved, so '
              f'they do not run: {"; ".join(local)}. Connect or remove those servers in /control-tower; for ~/.claude.json, '
              "`claude mcp remove --scope local` or remove the approvals from the vault's entry")
    if sandboxed and sys.platform.startswith('linux'):  # Claude Code's sandbox needs both on Linux (nothing on macOS)
        missing = [t for t in ('bwrap', 'socat') if not shutil.which(t)]
        r.add('FAIL' if missing else 'ok', 'sandbox tools',
              f'{" and ".join(missing)} missing: {", ".join(sandboxed)} run commands and refuse to run without the sandbox; '
              'installing bubblewrap and socat is a one-time task for an administrator' if missing else 'bwrap and socat found')
    for rel, level, text in vault_settings_findings(vault):
        r.add(level, f'vault file {rel}', text)
    answers = install.jload(os.path.join(vault, '.control-tower', 'answers.json'), {})
    for level, text in mcp_file_findings(vault, answers):
        r.add(level, 'vault file .mcp.json', text)
    check_connectors(r, vault, ct_home, safe_answers(vault))
    mine = answers.get('my_jobs') if isinstance(answers.get('my_jobs'), dict) else {}  # the doctor also runs on hand-broken answers
    for jid, cfg in sorted(mine.items()):
        why = skill_problem(vault, cfg.get('skill')) if isinstance(cfg, dict) else 'not a report record'
        if why:
            r.add('warn', f'job {jid}', f'its skill cannot run unattended: {why}; fix the skill or stop the report in /control-tower')
    outside = []
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if d not in ('.obsidian', '.git')]
        for n in dirs + files:
            p = os.path.join(root, n)
            if os.path.islink(p) and not os.path.realpath(p).startswith(os.path.realpath(vault) + os.sep):
                outside.append(os.path.relpath(p, vault))
    r.add('ok' if not outside else 'warn', 'no symlink leaves the vault', 'jobs search through symlinks, remove: ' + ', '.join(outside[:5]) if outside else '')
    sched = os.path.join(ct_home, 'schedule')
    if os.path.isdir(os.path.join(sched, 'launchd')) and shutil.which('plutil'):
        for f in sorted(os.listdir(os.path.join(sched, 'launchd'))):
            rc = subprocess.run(['plutil', '-lint', os.path.join(sched, 'launchd', f)], capture_output=True).returncode
            r.add('ok' if rc == 0 else 'FAIL', f'launchd file {f}')
    if os.path.isdir(sched):
        applied = scheduling.schedule_applied('cron' if os.path.isfile(os.path.join(sched, 'crontab.txt')) else 'launchd', sched)
        r.add('ok' if applied else 'warn', 'schedule generated',
              'jobs run on schedule only after --apply-schedule' if not applied else 'applied')
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--vault', required=True)
    ap.add_argument('--ct-home', help='runtime folder (default: the one recorded in the vault, else ~/.control-tower)')
    ap.add_argument('--claude-bin', default='claude')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    ct_home = args.ct_home
    if not ct_home:
        try:
            ct_home = json.load(open(os.path.join(os.path.expanduser(args.vault), '.control-tower', 'answers.json'), encoding='utf-8'))['ct_home']
        except (OSError, ValueError, KeyError):
            ct_home = '~/.control-tower'
    rep = check(args.vault, ct_home, args.claude_bin)
    if args.json:
        print(json.dumps(rep.items, indent=2))
    else:
        icons = {'ok': 'ok  ', 'warn': 'warn', 'FAIL': 'FAIL'}
        for i in rep.items:
            print(f"[{icons[i['level']]}] {i['check']}" + (f": {i['detail']}" if i['detail'] else ''))
        print(f"\n{sum(i['level'] == 'ok' for i in rep.items)} ok, {sum(i['level'] == 'warn' for i in rep.items)} warning(s), "
              f"{sum(i['level'] == 'FAIL' for i in rep.items)} failure(s)")
    sys.exit(1 if rep.failed else 0)


if __name__ == '__main__':
    main()
