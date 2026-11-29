#!/usr/bin/env python3
"""PreToolUse guard for unattended jobs (Claude Code hook).

Reads the hook event as JSON on stdin and exits with code 2 (block) when the call would
 * run a dangerous or outward-facing shell command,
 * read secrets,
 * write outside the vault, or inside the vault areas that jobs must not touch
   (.obsidian/, _system/templates/, CLAUDE.md).
Exit code 0 lets the call through. Standard library only.

Which commands and tools a job may use at all is decided by its permission rules (settings.json, `dontAsk` mode: anything
not allowed is refused). The guard is the second line: it refuses what no rule should ever let through.

Usage in a hook:  python3 guard.py --vault /path/to/vault
"""
import argparse
import collections
import fnmatch
import itertools
import json
import os
import pathlib
import re
import shlex
import sys

BASH_RULES = [
    (r'\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*[rR]', 'recursive delete'),
    (r'\bgit\s+(push|reset\s+--hard|clean|checkout\s+(-f|--force)|branch\s+-D|rebase|commit|merge)\b', 'git write operation'),
    (r'\bsudo\b', 'sudo'),
    (r'\b(curl|wget)\b[^|;&]*\|\s*(ba|z)?sh\b', 'pipe from the network to a shell'),
    (r'\bchmod\s+(-R\s+)?[0-7]*7[0-7]{2}\b', 'permissive chmod'),
    (r'\bdd\s+if=', 'raw disk write'),
    (r'\bmkfs\b', 'filesystem creation'),
    (r':\(\)\s*\{', 'fork bomb'),
    (r'\b(printenv|env)\s*($|[|;&>])', 'environment dump'),
    (r'(^|[\s/])\.env(\.[\w-]+)?\b', 'reads an .env file'),
    (r'\.ssh\b|id_(rsa|ed25519)|\.aws/credentials|\.netrc|\.npmrc|\.git-credentials|security\s+find-|\.config/gh\b|\.docker/config|\.kube/config|\.config/gcloud', 'reads credentials'),
    (r'\.claude/', 'reads Claude settings'),  # not for ls, find and grep: their paths get the read rule (skills, adapters, rules)
    (r'\bgh\s+(pr|issue)\s+(create|merge|close|reopen|comment|edit|review|ready)\b', 'GitHub write (pull request or issue)'),
    (r'\bgh\s+(repo|release|workflow|secret|variable)\s+(create|delete|edit|run|set|remove)\b', 'GitHub write (repository)'),
    (r'\bgh\s+api\b.*(\s-X\b|--method|\s-f\s|\s-F\s|--field|--raw-field|--input)', 'GitHub API write'),
    (r'\baws\b.*\b(delete|terminate|put|create|update|modify|attach|detach|run-instances|stop|start-instances|invoke)\b[-\w]*', 'cloud write operation'),
    (r'\baws\s+s3(api)?\s+(rm|rb|mv|sync|cp|put-|delete-)', 'cloud storage write'),
    (r'\b(kubectl|helm)\s+(delete|apply|create|replace|patch|scale|rollout|install|upgrade|uninstall)\b', 'cluster write operation'),
    (r'\bterraform\s+(apply|destroy|import|state\s+rm)\b', 'infrastructure change'),
    (r'\bdocker\s+(rm|rmi|kill|system\s+prune|volume\s+rm)\b', 'container destruction'),
    (r'\b(mysql|psql|sqlite3)\b.*\b(drop|delete|truncate|update|insert|alter)\b', 'database write'),
    # git log/diff --output=<path> (git accepts any abbreviation, quoted or not): the sandbox does not cover a nested CLAUDE.md
    (r'\s[\'"]?--o(u(t(p(u(t)?)?)?)?)?[\'"]?(=|\s+)[\'"]?[^\s\'"]*[./]', 'an option that writes a file'),
]
# Areas that an unattended job must never modify. `.claude` and `.control-tower` matter most: the vault's Claude settings are loaded by
# the job runner, so a job able to edit them could widen its own permissions or hooks for the next run.
# `.git` matters as much: a hook or `core.fsmonitor` written there would run as the user at the next git command.
# The single source of these lists: installer/plan.py imports them (job deny rules, files a pack may never ship).
PROTECTED = ('.obsidian', '_system/templates', '_system/dashboards', '.claude', '.control-tower', '.control-tower-backup', '.git', '.github', '.vscode')
PROTECTED_FILES_CASED = ('CLAUDE.md', 'CLAUDE.local.md', '.mcp.json')
PROTECTED_FILES = tuple(f.lower() for f in PROTECTED_FILES_CASED)  # compared lowercase: macOS and Windows file systems
WRITE_TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit'}
TAG_REST = r'''(?:[^>"']|"[^"]*"|'[^']*')*(?:["'][\s\S]*)?'''  # a tag to its end, a quoted > included; an unclosed quote runs on
REMOTE = re.compile(r'!\[[^\]\n]*\](\(\s*<?\s*(\w+:|//)|\s*\[)|url\(|<\s*(img|image|iframe|embed|object|video|audio|source|picture|svg|style|link|meta|base|form|input|script)\b|<\s*[a-z][\w-]*[\s/][^>]*=|^\s*\[[^\]\n]+\]:\s*<?\s*(\w+:|//)', re.I | re.M)

# Jobs may not create git, Claude, editor or Obsidian files anywhere in the vault (a nested .git/config runs code at the next
# git command; a nested CLAUDE.md becomes instructions for later jobs).
NESTED_PROTECTED = {'.git', '.claude', '.obsidian', '.vscode', '.github', '.control-tower', '.control-tower-backup'}
NESTED_PROTECTED_FILES = {'claude.md', 'claude.local.md', '.mcp.json'}


def real(path):
    return os.path.realpath(os.path.expanduser(path))


def inside(path, root):
    path, root = real(path), real(root)
    return path == root or path.startswith(root + os.sep)

# ----------------------------------------------------------------------------- path policy (one place)
# Inside the vault, jobs must READ their own instructions: skills, adapter notes, pack rules. The rest of `.claude` (settings,
# local files) stays unreadable, and nothing under `.claude` is writable (PROTECTED above).
VAULT_READABLE = ('.claude/skills', '.claude/adapters', '.claude/rules')
# One list of secret names, judged per path segment (case-insensitive). `.config/gh` and `.config/gcloud` are two-segment names.
SECRET_NAMES = ('.env', '.env.local', '.env.production', '.netrc', '.npmrc', '.git-credentials', 'id_rsa', 'id_ed25519',
                'credentials', '.ssh', '.aws', '.gnupg', '.kube', '.docker', '.claude', '.mcp.json')
SECRET_SEGMENT = re.compile(r'^(\.env.*|\.netrc|\.npmrc|\.git-credentials|id_rsa.*|id_ed25519.*|credentials.*'
                            r'|\.ssh|\.aws|\.gnupg|\.kube|\.docker|\.claude|\.mcp\.json)$', re.I)  # .mcp.json: server commands and keys
SECRET_PAIRS = (('.config', 'gh'), ('.config', 'gcloud'))
GLOB_META = re.compile(r'[{}\[\]\\]')  # brace, bracket and backslash syntax can rebuild an escaping path: refused outright
# Claude Code 2.1.332 gives jobs no Glob or Grep tool: they list and search with these, one plain command on vault paths
SEARCH_COMMANDS = {'ls', 'find', 'grep'}
SUBSTITUTION = re.compile(r'[`$\n]')  # the shell expands $ (also $'...') and backticks even inside double quotes
# Options are allowed by name, never refused by name: Claude Code's grep is ugrep, whose --filter and --pager run commands and
# --save-config writes a file. No option that follows a symlink out of the vault (grep -R or -S, find -L or -follow, ls -L).
GREP_FLAGS, GREP_ARG_FLAGS, LS_FLAGS = set('rnlLciEFwhHsvoqxz'), set('emABC'), set('1aAlRtrShdFp')
GREP_LONG = re.compile(r'--(include|exclude|exclude-dir|regexp|max-count|context|after-context|before-context)=.+|--(recursive|line-number'
                       r'|files-with-matches|files-without-match|count|ignore-case|extended-regexp|fixed-strings|word-regexp|no-filename'
                       r'|with-filename|invert-match|only-matching|no-messages)')
FIND_TESTS = re.compile(r'-(name|iname|path|ipath|type|mtime|mmin|newer|newermt|maxdepth|mindepth|size|empty|print|print0|not|and|or|o|a)|!|[-+]\d+[ckMG]?')  # a value: -mtime -1
ENV_ASSIGNMENT = re.compile(r'[A-Za-z_]\w*=')
WRAPPERS = {'env', 'command', 'builtin', 'exec', 'nice', 'timeout', 'time', 'nohup', 'stdbuf', 'xargs'}  # run another command, whose paths the guard would not see


def vault_rel(path, vault):
    """The ONLY way to get a vault-relative path: symlinks resolved, '/'-separated, lowercase. None when outside the vault."""
    p, v = real(path), real(vault)
    if p == v:
        return ''
    if not p.startswith(v + os.sep):
        return None
    return os.path.relpath(p, v).replace(os.sep, '/').lower()


def secret_segment(seg, wildcard=False):
    """A path segment that is, or (as a glob) could match, a secret name. Pure `*` / `**` are allowed."""
    if SECRET_SEGMENT.match(seg):
        return True
    if wildcard and re.search(r'[*?]', seg) and not re.fullmatch(r'\*+', seg):
        return any(re.match(fnmatch.translate(seg), n, re.I) for n in SECRET_NAMES)
    return False


def secret_in(segs):
    return any(secret_segment(x) for x in segs) or any(tuple(segs[i:i + 2]) == pair for pair in SECRET_PAIRS for i in range(len(segs)))


def read_reason(path, vault):
    """Read rule, shared by Read, the search root and the static prefix of a glob."""
    rel = vault_rel(path, vault)
    if rel is None:
        return f'jobs may only read inside the vault: {path}'  # blocks ~/.ssh, ~/.aws, ~/.claude, /etc... in one rule
    segs = [x for x in rel.split('/') if x]
    readable = any(rel == d or rel.startswith(d + '/') for d in VAULT_READABLE)
    if secret_in(segs[1:] if readable else segs):  # in a readable folder, `.claude` itself is not the secret
        return f'secret file: {path}'
    return None


def loads(text):
    """What in a note Obsidian would load, each with what follows it (a tag to its end, else the rest of its line), counted."""
    return collections.Counter(m.group(0) + re.match(TAG_REST if m.group(0).startswith('<') else r'.*', text[m.end():]).group(0)
                               for m in REMOTE.finditer(text))


def remote_reason(tool, inp, path):
    """A write may add nothing Obsidian would load: judged on the note it leaves (an edit's pieces together) and on each piece."""
    before = pathlib.Path(path).read_text(encoding='utf-8', errors='replace') if os.path.isfile(path) else ''
    after = str(inp.get('content') or '') if tool == 'Write' else before
    edits = [inp] if tool == 'Edit' else [e for e in inp.get('edits') or [] if isinstance(e, dict)]
    for e in edits:
        old, new = str(e.get('old_string', '')), str(e.get('new_string', ''))
        if not isinstance(e.get('replace_all', False), bool) or old not in after and re.search(r'[][()<]|url', new, re.I):
            return 'no HTML tag or remote image in a note: this edit cannot be placed to judge it'  # it could complete one
        after = after.replace(old, new, -1 if e.get('replace_all') is True else 1)
    pieces = '\n'.join(str(e.get('new_string', '')) for e in edits)
    if loads(after) - loads(before) or loads(pieces) - loads(before):
        return 'no HTML tag or remote image in a note: Obsidian would load it when it opens'
    return None


def write_reason(path, vault):
    rel = vault_rel(path, vault)
    if rel is None:
        return f'write outside the vault: {path}'
    if rel in PROTECTED_FILES or any(rel == p or rel.startswith(p + '/') for p in PROTECTED):
        return f'jobs must not modify {rel}'
    segs = [x for x in rel.split('/') if x]
    if any(x in NESTED_PROTECTED for x in segs) or (segs and segs[-1] in NESTED_PROTECTED_FILES):
        # a nested .git/config can run code at the next git command; a nested CLAUDE.md becomes instructions for later jobs
        return f'jobs must not create git, Claude, editor or Obsidian files anywhere in the vault: {rel}'
    if secret_in([x for x in rel.split('/') if x]):
        return f'secret file: {path}'
    if not rel.lower().endswith('.md'):  # nothing a tool could run: an MCP server or a command may look in the vault first
        return f'jobs write only Markdown notes (.md): {rel}'
    return None


def pattern_reason(pat, base, vault):
    """A path or glob from a search: the static prefix gets the read rule (a real path), each wildcard segment the secret check."""
    if GLOB_META.search(pat) or pat.startswith('~'):
        return f'glob syntax not allowed in jobs: {pat}'
    segments = [x for x in pat.split('/') if x]
    if '..' in segments:
        return f'pattern escapes the vault: {pat}'
    static = []
    for x in segments:
        if re.search(r'[*?]', x):
            break
        static.append(x)
    # always judged, even when empty: an absolute pattern that starts with a wildcard (`/**/x`) is rooted at `/`, outside the vault
    target = '/' + '/'.join(static) if pat.startswith('/') else os.path.join(base, *static)
    reason = read_reason(target, vault)
    if reason:
        return f'pattern {reason}: {pat}'
    if any(secret_segment(x, wildcard=True) for x in segments[len(static):]):
        return f'pattern targets a secret file: {pat}'
    return None


def search_reason(tool, inp, event, vault):
    """Glob and Grep. The search root (path, else the hook's cwd) and the static prefix of the glob are real paths: they get the
    read rule. The wildcard tail is only names: each segment gets the secret check. Fails closed when no root is known."""
    base = inp.get('path') or event.get('cwd')
    if base and not os.path.isabs(os.path.expanduser(base)):  # relative to the job's directory, not the hook's
        base = os.path.join(event.get('cwd') or vault, base)
    if not base:
        return 'search root unknown: refusing to search'
    reason = read_reason(base, vault)
    if reason:
        return f'search root: {reason}'
    pat = inp.get('pattern') if tool == 'Glob' else inp.get('glob')
    return pattern_reason(str(pat), base, vault) if pat else None


def unquoted(cmd):
    """The characters the shell reads outside quotes (an escaped character counts as quoted)."""
    out, quote, esc = [], None, False
    for c in cmd:
        if esc:
            esc = False
        elif c == '\\' and quote != "'":
            esc = True
        elif quote:
            quote = None if c == quote else quote
        elif c in '"\'':
            quote = c
        else:
            out.append(c)
    return ''.join(out)


def search_command_reason(words, cmd, event, vault):
    """ls, find and grep: one plain command, no file it would run or read for a pattern, and every path a readable vault path
    (a grep pattern is not a path: `grep -E "a|b"` is fine).
    A recursive search may cross the vault's secret files: the sandbox denies reading them (sandbox_settings in the installer)."""
    name, args, paths, given = words[0], words[1:], [], False
    refused = f'{name} option not allowed in jobs: {cmd[:120]}'
    if SUBSTITUTION.search(cmd) or re.search(r'[|;&<>()#]', unquoted(cmd)):  # the guard and the shell end the command at the same place
        return f'one plain command, without pipes, redirections, comments or substitutions: {cmd[:120]}'
    if re.search(r'[{}*?\[\]~]|(^|\s)=', unquoted(cmd)):  # the shell would turn a pattern into more paths: grep {.,/etc/x}, zsh =gh
        return f'quote every pattern and glob ("--include=*.md", find -name "*.md"), with no unquoted wildcard or brace: {cmd[:120]}'
    if name == 'find':
        if args and args[0].startswith('-'):
            return f'find starts with the folders it lists: {cmd[:120]}'
        paths = list(itertools.takewhile(lambda a: not a.startswith(('-', '(', '!')), args))
        tests = args[len(paths):]
        if any(a.startswith('-') and not FIND_TESTS.fullmatch(a) for a in tests):
            return refused
        paths += [tests[i + 1] for i, a in enumerate(tests[:-1]) if a == '-newer']  # compared by date: a vault path like the others
    elif name == 'grep':
        skip, done = False, False
        for a in args:
            if skip:
                skip = False
            elif done or not a.startswith('-') or a == '-':
                paths.append(a)
            elif a == '--':
                done = True
            elif a in ('--include', '--exclude', '--exclude-dir'):
                skip = True
            elif a.startswith('--'):
                if not GREP_LONG.fullmatch(a):
                    return refused
                given = given or a.startswith('--regexp=')
            else:
                for k, c in enumerate(a[1:]):
                    if c in GREP_ARG_FLAGS:  # its argument is the rest of this word, else the next word
                        given, skip = given or c == 'e', k == len(a) - 2
                        break
                    if c not in GREP_FLAGS:
                        return refused
        paths = paths if given else paths[1:]  # without -e, the first operand is the pattern
    else:
        if any(a.startswith('--') or (a.startswith('-') and set(a[1:]) - LS_FLAGS) for a in args):
            return refused
        paths = [a for a in args if not a.startswith('-')]
    for p in paths or ['.']:
        reason = pattern_reason(p, event.get('cwd') or vault, vault)
        if reason:
            return reason
    return None


def own_tool_result(path, event):
    """Claude Code saves a large tool output under ~/.claude/projects/<project>/<session>/tool-results/ and the job then reads it
    back. Only that folder of THIS session is readable (not other sessions, not other projects)."""
    sid, transcript = str(event.get('session_id') or ''), str(event.get('transcript_path') or '')
    projects = real('~/.claude/projects')
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,}', sid) or not transcript or not inside(transcript, projects):
        return False
    folder = os.path.join(os.path.dirname(real(transcript)), sid, 'tool-results')
    return inside(path, folder) and not os.path.islink(path)


def check(event, vault):
    """Return a human-readable reason when the call must be blocked, else None. One rule per tool family."""
    tool = event.get('tool_name', '')
    inp = event.get('tool_input') or {}
    if tool == 'Bash':
        cmd = str(inp.get('command', ''))
        search = cmd.split(None, 1)[0] in SEARCH_COMMANDS if cmd.strip() else False
        for rx, reason in BASH_RULES:
            if re.search(rx, cmd, re.I) and not (search and rx == r'\.claude/'):
                return f'{reason}: {cmd[:120]}'
        try:
            words = shlex.split(cmd)
        except ValueError:
            return f'unreadable command: {cmd[:120]}'
        if words and os.path.basename(words[0]) == 'env' and any(ENV_ASSIGNMENT.match(w) for w in words[1:3]):  # the permission rule is `VAR=x cmd`: with env it never matches
            return f'write the variable before the command, `VAR=x cmd ...`, never `env VAR=x cmd`: {cmd[:120]}'
        first = next((w for w in words if not ENV_ASSIGNMENT.match(w)), '')
        if os.path.basename(first) in WRAPPERS and any(os.path.basename(w) in SEARCH_COMMANDS for w in words):  # nice grep -r x /Users: no path check
            return f'run ls, find and grep by name, with nothing before them: {cmd[:120]}'
        if os.path.basename(first) in SEARCH_COMMANDS and words[0] not in SEARCH_COMMANDS:  # LC_ALL=C grep, /usr/bin/grep
            return f'run ls, find and grep by name, with nothing before them: {cmd[:120]}'
        return search_command_reason(words, cmd, event, vault) if words and words[0] in SEARCH_COMMANDS else None
    if tool in ('Glob', 'Grep'):
        if tool == 'Grep' and inp.get('path') and not inp.get('glob') and own_tool_result(os.path.join(event.get('cwd') or vault, os.path.expanduser(str(inp['path']))), event):
            return None  # searching the job's own saved output
        return search_reason(tool, inp, event, vault)
    path = inp.get('file_path') or inp.get('notebook_path') or inp.get('path')
    path = os.path.join(event.get('cwd') or vault, path) if path and not os.path.isabs(os.path.expanduser(path)) else path  # relative to the job's dir
    if not path:
        return None
    if tool in WRITE_TOOLS:
        return write_reason(path, vault) or remote_reason(tool, inp, path)
    if tool == 'Read':
        return None if own_tool_result(path, event) else read_reason(path, vault)
    return None


# Unattended jobs run in the vault and load its project settings. Only these keys, with these values, cannot widen what a job
# does; anything else (allow rules, hooks, env, additionalDirectories, apiKeyHelper, enabled MCP servers...) is risky: the
# installer and the doctor report it, and the runner refuses to start a job.
HARMLESS_SETTINGS = {'enabledMcpjsonServers': [], 'enableAllProjectMcpServers': False, '$schema': None}


def risky_settings(path):
    """Keys of a vault settings file that could widen unattended jobs ([] when harmless or absent). Unreadable counts as risky."""
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return ['(unreadable)']
    if not isinstance(data, dict):
        return ['(not an object)']
    return sorted(k for k, v in data.items() if k not in HARMLESS_SETTINGS or (HARMLESS_SETTINGS[k] is not None and v != HARMLESS_SETTINGS[k]))


# Runner launch policy lives here too: this file is the only one shared by the copied runtime, the installer and the doctor.
# A claude.ai connector's tools, as local jobs see them (plan.connector_server); no MCP server may be named claude_ai_* (plan.SERVER_NAME).
CONNECTOR_RULE = 'mcp__claude_ai_'
LOCAL_MCP_KEYS = ('mcpServers', 'enabledMcpjsonServers', 'enableAllProjectMcpServers')


def uses_connectors(settings):
    """Whether a job's settings allow a claude.ai connector tool: it then starts without --strict-mcp-config."""
    allow = ((settings or {}).get('permissions') or {}).get('allow') or []
    return any(str(r).startswith(CONNECTOR_RULE) for r in allow)


def local_mcp_keys(vault, config=None):
    """What Claude Code's own state (~/.claude.json, or under $CLAUDE_CONFIG_DIR) sets for the vault or the git root above it
    that would start MCP servers without --strict-mcp-config: local-scope servers or .mcp.json approvals. Unreadable counts as set."""
    path = config or os.path.join(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~'), '.claude.json')
    if not os.path.isfile(path):
        return []
    here = pathlib.Path(os.path.realpath(os.path.expanduser(vault)))
    roots = {str(here)} | {str(p) for p in here.parents if (p / '.git').exists()}  # Claude Code may key a project by its git root
    try:
        with open(path, encoding='utf-8') as fh:
            projects = json.load(fh).get('projects') or {}
        entries = [e for p, e in projects.items() if isinstance(e, dict) and os.path.realpath(os.path.expanduser(p)) in roots]
    except (OSError, ValueError, AttributeError):
        return ['(unreadable)']
    return sorted({k for e in entries for k in LOCAL_MCP_KEYS if e.get(k)})


def unapproved_servers(vault, jobs_dir):
    """Servers of the vault's .mcp.json whose entry is no job's approved copy (jobs/<id>/mcp.json): a job run without
    --strict-mcp-config must not be able to start them, whether or not Claude Code would (runtime fact F2c)."""
    path = os.path.join(os.path.expanduser(vault), '.mcp.json')
    if not os.path.isfile(path):
        return []
    copies = []
    for job in sorted(os.listdir(jobs_dir)) if os.path.isdir(jobs_dir) else []:
        try:
            with open(os.path.join(jobs_dir, job, 'mcp.json'), encoding='utf-8') as fh:
                copies.append(json.load(fh).get('mcpServers') or {})
        except (OSError, ValueError, AttributeError):
            continue
    try:
        with open(path, encoding='utf-8') as fh:
            declared = json.load(fh).get('mcpServers') or {}
        return sorted(str(n) for n, e in declared.items() if not any(isinstance(c, dict) and c.get(n) == e for c in copies))
    except (OSError, ValueError, AttributeError):
        return ['(unreadable .mcp.json)']


def connector_launch_problems(vault, jobs_dir):
    """Why a job that loads claude.ai connectors may not start now: what it could start beyond its approved MCP servers."""
    local, unapproved = local_mcp_keys(vault), unapproved_servers(vault, jobs_dir)
    return ([f'Claude Code\'s ~/.claude.json sets {", ".join(local)} for the vault'] if local else []) + \
        ([f'the vault\'s .mcp.json has {", ".join(unapproved)}, which no report is connected to as it is now'] if unapproved else [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vault', required=True)
    args = ap.parse_args()
    try:
        event = json.load(sys.stdin)
        reason = check(event, args.vault)
    except Exception as exc:  # fail closed: an event the guard cannot read is refused (exit 1 would let it through)
        print(f'BLOCKED by control-tower guard: cannot check this call ({type(exc).__name__})', file=sys.stderr)
        sys.exit(2)
    if reason:
        print(f'BLOCKED by control-tower guard: {reason}', file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


if __name__ == '__main__':
    main()
