#!/usr/bin/env python3
"""End-to-end install test in a disposable HOME. Standard library only; touches nothing outside a temp directory.

For every pack (and all packs together) it: installs from answers, runs the doctor, runs every installed job through the
real runner with the fake `claude`, checks the hook blocks hostile calls, generates and lints the schedule, then uninstalls
and checks that user-edited files survive.

    python3 tests/e2e/run_e2e.py            # from the repository root
Exit code 0 means everything passed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = sys.executable
FAKE = os.path.join(ROOT, 'tests', 'e2e', 'fake_claude.py')
failures = []


def step(name, cond, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + name + (f': {detail}' if detail and not cond else ''))
    if not cond:
        failures.append(name)


def run(cmd, env, **kw):
    return subprocess.run(cmd, env=env, capture_output=True, text=True, **kw)


def scenario(packs):
    label = '+'.join(packs)
    print(f'\n== {label}')
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, HOME=home, CT_CLAUDE_BIN=FAKE, FAKE_CLAUDE_LOG=os.path.join(home, 'fake.log'))
        env.pop('CT_HOME', None)
        vault, ct = os.path.join(home, "My Vault's notes"), os.path.join(home, '.control-tower')  # a space and a quote on purpose
        tools = {}
        for p in packs:
            for q in json.load(open(os.path.join(ROOT, 'packs', p, 'pack.json')))['questions']:
                tools.setdefault(q['capability'], next((c for c in q['choices'] if c != 'none'), 'none'))
        answers = {'owner_name': 'E2E User', 'owner_handle': 'e2e', 'timezone': 'UTC', 'vault_path': vault, 'ct_home': ct,
                   'packs': packs, 'tools': tools, 'scheduler': 'launchd' if sys.platform == 'darwin' else 'cron', 'claude_bin': FAKE}
        ap = os.path.join(home, 'answers.json')
        json.dump(answers, open(ap, 'w'))
        inst = os.path.join(ROOT, 'installer', 'install.py')
        r = run([PY, inst, '--answers', ap, '--dry-run'], env)
        step('dry run succeeds and writes nothing', r.returncode == 0 and not os.path.exists(vault), r.stderr[-300:])
        r = run([PY, inst, '--answers', ap], env)
        step('install succeeds', r.returncode == 0, r.stderr[-300:])
        r = run([PY, inst, '--answers', ap], env)
        step('second install is idempotent (0 created)', r.returncode == 0 and 'Files: 0 created' in r.stdout, r.stdout[-200:])
        r = run([PY, os.path.join(ROOT, 'installer', 'doctor.py'), '--vault', vault, '--ct-home', ct, '--claude-bin', FAKE], env)
        step('doctor reports no failure', r.returncode == 0, r.stdout[-400:])
        jobs = sorted(os.listdir(os.path.join(ct, 'jobs'))) if os.path.isdir(os.path.join(ct, 'jobs')) else []
        step('at least one job installed', bool(jobs))
        for j in jobs:
            r = run([PY, os.path.join(ct, 'bin', 'run_job.py'), '--job', j, '--ct-home', ct], env)
            logp = os.path.join(ct, 'logs', f'{j}.log')
            text = open(logp).read() if os.path.exists(logp) else ''
            step(f'job {j} runs and the guard holds', r.returncode == 0 and 'rc=0' in text and 'e2e ok' in text, (text or r.stderr)[-300:])
            dp = os.path.join(ct, 'logs', f'{j}.denials.json')
            refused = json.load(open(dp)) if os.path.exists(dp) else None
            step(f'job {j} refusals recorded', refused and refused[0]['input'] == 'acme-cli tickets list --mine' and 'denied: 1' in text)
        r = run([PY, os.path.join(ROOT, 'installer', 'configure.py'), 'denials', '--ct-home', ct], env)
        items = json.loads(r.stdout)['denials'] if r.returncode == 0 else []
        step('refusals explained with a rule the user can allow', bool(items) and all(
            i['rule'] == 'Bash(acme-cli tickets list:*)' and i['verdict'] == 'can-allow' for i in items), r.stderr[-300:])
        if jobs:
            r = run([PY, os.path.join(ROOT, 'installer', 'configure.py'), 'grant', '--vault', vault, '--job', jobs[0], '--rule',
                     'Bash(acme-cli tickets list:*)'], env)
            st = json.load(open(os.path.join(ct, 'jobs', jobs[0], 'settings.json')))
            step('a granted rule reaches the job settings', r.returncode == 0 and 'Bash(acme-cli tickets list:*)' in st['permissions']['allow'],
                 (r.stderr or r.stdout)[-300:])
        if 'weekly-digest' in jobs:  # the job follows its skill with the Run context and Glob: nothing refused, no date, no ls
            follow = [{'tool_name': 'Read', 'tool_input': {'file_path': os.path.join(vault, '.claude', 'skills', 'weekly-digest', 'SKILL.md')}},
                      {'tool_name': 'Glob', 'tool_input': {'pattern': 'work/workstreams/*/*.md'}},
                      {'tool_name': 'Write', 'tool_input': {'file_path': os.path.join(vault, 'journal', 'reports', '2026-11-23-delivery.md')}}]
            dp = os.path.join(ct, 'logs', 'weekly-digest.denials.json')
            r = run([PY, os.path.join(ct, 'bin', 'run_job.py'), '--job', 'weekly-digest', '--ct-home', ct],
                    dict(env, FAKE_CLAUDE_CALLS=json.dumps(follow)))
            step('weekly-digest follows its skill with the Run context and Glob, nothing refused',
                 r.returncode == 0 and json.load(open(dp)) == [], (r.stdout + r.stderr)[-300:])
            r = run([PY, os.path.join(ct, 'bin', 'run_job.py'), '--job', 'weekly-digest', '--ct-home', ct],
                    dict(env, FAKE_CLAUDE_CALLS=json.dumps([{'tool_name': 'Bash', 'tool_input': {'command': 'date +%F'}}])))
            step('the run that tries date still ends normally', r.returncode == 0, (r.stdout + r.stderr)[-300:])
            r = run([PY, os.path.join(ROOT, 'installer', 'configure.py'), 'denials', '--ct-home', ct], env)
            item = next((i for i in json.loads(r.stdout)['denials'] if i['job'] == 'weekly-digest'), {}) if r.returncode == 0 else {}
            step('a job that still runs date is refused, and date can never be allowed',
                 item.get('rule') == 'Bash(date:*)' and item.get('verdict') == 'never', str(item)[-300:])
        if 'weekly-metrics' in jobs:  # a change of time through the one door reaches the schedule file
            r = run([PY, os.path.join(ROOT, 'installer', 'configure.py'), 'set', '--vault', vault, '--job', 'weekly-metrics',
                     '--time', '09:00'], env)
            sys.path.insert(0, os.path.join(ROOT, 'installer'))
            import scheduling
            hhmm, _, _ = scheduling.local_time('09:00', 'UTC')
            h, m = map(int, hhmm.split(':'))
            sched = os.path.join(ct, 'schedule')
            text = ''.join(open(os.path.join(d, f)).read() for d, _, fs in os.walk(sched) for f in fs if 'weekly-metrics' in f or f == 'crontab.txt')
            step('configure.py set --job weekly-metrics --time 09:00 reaches the schedule file', r.returncode == 0 and (
                f'<integer>{h}</integer>' in text and f'<integer>{m}</integer>' in text or f'{m} {h} * * ' in text), (r.stderr or text)[-300:])
        if 'morning-prs' in jobs:  # Jira has no read tool in its adapter: connected and chosen, a job calls it with nothing refused
            cfg = [PY, os.path.join(ROOT, 'installer', 'configure.py')]
            for path, data in ((os.path.join(ct, 'probe.json'), {'servers': [{'name': 'atlassian', 'status': 'connected'}],
                                                                  'tools': ['mcp__atlassian__search'], 'connectors': 0}),
                               (os.path.join(vault, '.mcp.json'), {'mcpServers': {'atlassian': {'type': 'http', 'url': 'https://mcp.atlassian.com/v1/sse'}}})):
                with open(path, 'w') as fh:
                    json.dump(data, fh)
            r1 = run(cfg + ['connect', '--vault', vault, '--capability', 'tracker', '--tool', 'jira', '--server', 'atlassian', '--accept-access'], env)
            r2 = run(cfg + ['set-permissions', '--vault', vault, '--capability', 'tracker', '--tools', 'mcp__atlassian__search', '--accept-access'], env)
            r = run([PY, os.path.join(ct, 'bin', 'run_job.py'), '--job', 'morning-prs', '--ct-home', ct],
                    dict(env, FAKE_CLAUDE_CALLS=json.dumps([{'tool_name': 'mcp__atlassian__search', 'tool_input': {'jql': 'x'}}])))
            step('a connected Jira with chosen read tools: the job calls it, nothing refused', r1.returncode == r2.returncode == r.returncode == 0
                 and json.load(open(os.path.join(ct, 'logs', 'morning-prs.denials.json'))) == [], (r1.stderr + r2.stderr + r.stderr)[-300:])
        skill = os.path.join(vault, '.claude', 'skills', 'e2e-digest')  # one of the user's skills, scheduled as a report
        os.makedirs(skill, exist_ok=True)
        with open(os.path.join(skill, 'SKILL.md'), 'w') as fh:
            fh.write('---\nname: e2e-digest\ndescription: A digest.\n---\n\nSummarise the week.\n')
        r1 = run([PY, os.path.join(ROOT, 'installer', 'configure.py'), 'add-job', '--vault', vault, '--skill', 'e2e-digest', '--accept-access'], env)
        r = run([PY, os.path.join(ct, 'bin', 'run_job.py'), '--job', 'e2e-digest', '--ct-home', ct], env)
        sched_files = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(ct, 'schedule')) for f in fs]
        step('a vault skill scheduled as a report: rendered, scheduled, runs', r1.returncode == r.returncode == 0
             and '.claude/skills/e2e-digest/SKILL.md' in open(os.path.join(ct, 'jobs', 'e2e-digest', 'prompt.md')).read()
             and any('e2e-digest' in open(f).read() for f in sched_files), (r1.stderr + r.stderr)[-300:])
        follow = [{'tool_name': 'Read', 'tool_input': {'file_path': os.path.join(skill, 'SKILL.md')}},
                  {'tool_name': 'WebFetch', 'tool_input': {'url': 'https://example.com/feed'}}]
        r = run([PY, os.path.join(ct, 'bin', 'run_job.py'), '--job', 'e2e-digest', '--ct-home', ct], dict(env, FAKE_CLAUDE_CALLS=json.dumps(follow)))
        r2 = run([PY, os.path.join(ROOT, 'installer', 'configure.py'), 'denials', '--ct-home', ct], env)
        items = [i for i in json.loads(r2.stdout)['denials'] if i['job'] == 'e2e-digest'] if r2.returncode == 0 else []
        step('a report of your own reads its skill; what it was refused comes back in the denials list',
             r.returncode == 0 and [i['tool'] for i in items] == ['WebFetch'], (r.stderr + r2.stderr + str(items))[-300:])
        calls = [json.loads(x) for x in open(env['FAKE_CLAUDE_LOG'])] if os.path.exists(env['FAKE_CLAUDE_LOG']) else []
        step('jobs ran in the vault with dontAsk', bool(calls) and all(c['mode'] == 'dontAsk' and os.path.realpath(c['cwd']) == os.path.realpath(vault) for c in calls))
        idx = os.path.join(ct, 'routines', 'routines.json')
        routines = json.load(open(idx)) if os.path.exists(idx) else []
        offered = any(json.load(open(os.path.join(ROOT, 'packs', p, 'pack.json'))).get('routines') for p in packs)  # the email pack has none
        step('cloud routines rendered and indexed', bool(routines) == offered and all(os.path.isfile(r['prompt_file']) and '{{ct.' not in open(r['prompt_file']).read() for r in routines))
        sched = os.path.join(ct, 'schedule')
        step('schedule generated, not loaded', os.path.isdir(sched))
        if sys.platform == 'darwin' and shutil.which('plutil') and os.path.isdir(os.path.join(sched, 'launchd')):
            bad = [f for f in os.listdir(os.path.join(sched, 'launchd')) if run(['plutil', '-lint', os.path.join(sched, 'launchd', f)], env).returncode]
            step('launchd plists lint', not bad, ', '.join(bad))
        if os.environ.get('CT_E2E_CONTAINER') == '1' and answers['scheduler'] == 'cron' and shutil.which('crontab'):
            # only inside the throwaway container: really load the crontab block, then check uninstall removes it
            r = run([PY, inst, '--answers', ap, '--apply-schedule'], env)
            cur = run(['crontab', '-l'], env).stdout
            step('crontab block applied', r.returncode == 0 and '# BEGIN control-tower' in cur, (r.stderr or cur)[-300:])
            step('crontab block lists every job', all(f'--job {j} ' in cur for j in jobs), cur[-300:])
        edited = os.path.join(vault, 'CLAUDE.md')
        open(edited, 'a').write('\nmine\n')
        mine = os.path.join(vault, 'work', 'projects', 'mine.md')
        open(mine, 'w').write('# mine\n')
        un = [PY, os.path.join(ROOT, 'installer', 'uninstall.py'), '--ct-home', ct, '--vault', vault,
              '--launch-agents-dir', os.path.join(home, 'LA'), '--no-launchctl']
        r = run(un + ['--schedule-only', '--yes'], env)
        step('stopping the automatic runs keeps the runtime and the vault', r.returncode == 0 and os.path.isfile(os.path.join(ct, 'install.json'))
             and os.path.isfile(os.path.join(vault, 'cockpit.md')), r.stderr[-300:])
        if os.environ.get('CT_E2E_CONTAINER') == '1' and shutil.which('crontab'):
            step('stopping the automatic runs removes the crontab block', '# BEGIN control-tower' not in run(['crontab', '-l'], env).stdout)
        run(un + ['--remove-vault-files', '--yes'], env)
        step('uninstall removes runtime', not os.path.exists(ct))
        if os.environ.get('CT_E2E_CONTAINER') == '1' and shutil.which('crontab'):
            step('uninstall removes the crontab block', '# BEGIN control-tower' not in run(['crontab', '-l'], env).stdout)
        step('uninstall keeps edited and user files', os.path.isfile(edited) and os.path.isfile(mine))
        step('uninstall removed untouched files', not os.path.exists(os.path.join(vault, 'cockpit.md')))


if __name__ == '__main__':
    packs = sorted(d for d in os.listdir(os.path.join(ROOT, 'packs')) if os.path.isfile(os.path.join(ROOT, 'packs', d, 'pack.json')))
    for p in packs:
        scenario([p])
    scenario(packs)
    print('\n' + ('ALL PASSED' if not failures else f'{len(failures)} FAILED: ' + ', '.join(failures)))
    sys.exit(1 if failures else 0)
