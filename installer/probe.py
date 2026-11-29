"""What a job sees, checked by running Claude once in the vault the way a job runs: the vault's .mcp.json servers
(`configure.py probe`) or claude.ai connectors (`configure.py probe --connector`). Standard library only (Python 3.9+)."""
import json
import os
import shlex
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plan import (CONNECTORS_PROBE, MCP_TOOL, READ_VERBS, REPO, claude_bin, connector_deny, connector_server, expand, guard_rules,  # noqa: E402
                  jload, mcp_server, name_words, permission_problem)

CONFIGURE = os.path.join(HERE, 'configure.py')  # the command a user runs to probe again


def probe_result(init):
    """Servers and MCP tools a job sees, from Claude Code's init message. claude.ai connectors are counted, not listed: a job
    started with --strict-mcp-config never loads them (probe --connector checks one)."""
    connector = lambda s: str(s).startswith(('claude.ai ', guard_rules.CONNECTOR_RULE))
    servers = [{'name': s.get('name'), 'status': s.get('status')} for s in init.get('mcp_servers') or [] if not connector(s.get('name'))]
    return {'servers': servers, 'tools': sorted(t for t in init.get('tools') or [] if t.startswith('mcp__') and not connector(t)),
            'connectors': sum(1 for s in init.get('mcp_servers') or [] if connector(s.get('name')))}


PROBE_DENY = ['Read', 'Grep', 'Glob', 'Bash', 'Edit', 'Write', 'WebFetch', 'WebSearch', 'Agent', 'Skill']  # a probe reads no file, runs nothing


def probe_run(claude, vault, prompt, servers, strict, turns=1, allow=()):
    """One run in the vault the way a job runs, only `allow` allowed: (its init message, its stream-json messages, None) or an error."""
    risky = guard_rules.risky_settings(os.path.join(expand(vault), '.claude', 'settings.json'))
    if risky:  # project settings load into the probe as into every job: the runner refuses them, so does the probe
        return None, [], f"the vault's .claude/settings.json sets {', '.join(risky)}, which would widen the probe: check my setup says what to do"
    with tempfile.TemporaryDirectory() as tmp:
        settings, config = os.path.join(tmp, 'settings.json'), os.path.join(tmp, 'mcp.json')
        with open(settings, 'w') as fh:
            json.dump({'permissions': {'allow': list(allow), 'deny': PROBE_DENY}}, fh)
        with open(config, 'w') as fh:  # only the servers named, as a job loads them: never the rest of .mcp.json
            json.dump({'mcpServers': servers}, fh)
        try:
            r = subprocess.run([claude, '-p', prompt, '--model', 'haiku', '--max-turns', str(turns),
                                '--permission-mode', 'dontAsk', '--setting-sources', 'project', '--settings', settings,
                                '--mcp-config', config, *(['--strict-mcp-config'] if strict else []),
                                '--output-format', 'stream-json', '--verbose'],
                               cwd=expand(vault), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, [], f'could not run {claude}: {exc}'
    msgs = []
    for line in r.stdout.splitlines():
        try:
            msgs.append(json.loads(line))
        except ValueError:
            continue
    msgs = [m for m in msgs if isinstance(m, dict)]
    init = next((m for m in msgs if m.get('type') == 'system' and m.get('subtype') == 'init'), None)
    return init, msgs, None if init else f'{claude} did not report what it sees: {one_line(r.stderr.strip()[-300:])}'


def content_items(msgs, kind):
    """The content blocks of one kind (tool_use, tool_result) in a run's messages."""
    return [c for m in msgs if isinstance(m.get('message'), dict) for c in m['message'].get('content') or [] if isinstance(c, dict) and c.get('type') == kind]


def one_line(text, limit=300):
    """Untrusted text (a connector's answer, Claude's stderr) on one printable line, cut to `limit` characters."""
    return ' '.join(''.join(ch if ch.isprintable() else ' ' for ch in str(text)).split())[:limit]


def result_text(item):
    """What a tool result says, on one line."""
    body = item.get('content')
    parts = [body] if isinstance(body, str) else [str(b.get('text') or '') for b in body if isinstance(b, dict)] if isinstance(body, list) else []
    return one_line(' '.join(parts)) or 'an error with no text'


def unchecked(failed_run, result, ids, got):
    """Why a probe has no proof of a connector's call (`ids`, its results `got`): the run failed or ended early, or the call
    never happened or never came back."""
    if failed_run:
        return failed_run
    if ids and not got:
        return 'the tool was called but its result never came back'
    if not result:
        error = next((c for c in got if c.get('is_error')), None)
        return 'the run ended without a result message' + (f'; its call said: {result_text(error)}' if error else '')
    if result.get('subtype') == 'error_max_turns':
        return f"the run reached its {result.get('num_turns', 'last')} turns before the call"
    if result.get('subtype') not in (None, 'success'):
        return f"the run ended with {one_line(result['subtype'], 60)} before the call"
    return 'the tool was never called'


def verb(tool):
    """The first word of an MCP tool's name: `list` for list_labels."""
    return (name_words(MCP_TOOL.match(tool).group(2)) or [''])[0]


def call_candidate(tools, deny=()):
    """The read tool a probe calls to check that Claude Code lets a job use the connector, never one the kit denies: a `list` first."""
    reads = sorted(t for t in tools if t not in deny and not permission_problem(t) and verb(t) in READ_VERBS)
    return next((t for t in reads if verb(t) == 'list'), reads[0] if reads else None)


def probe_connectors(args, home):
    """The named claude.ai connectors as a job that loads them sees them: their tools, found with ToolSearch (they load after
    init), then one call of a read tool with its exact allow rule, since Claude Code refuses some connectors' tools all the same."""
    local = guard_rules.connector_launch_problems(args.vault, os.path.join(home, 'jobs'))
    if local:
        print(f'error: a run that loads claude.ai connectors could start MCP servers that are not approved ({"; ".join(local)}), so '
              'neither the probe nor such a report runs until they are removed or connected', file=sys.stderr)
        return 2
    claude, names = claude_bin(home), sorted(set(args.connector))
    queries = ' '.join(f'"{connector_server(n)}"' for n in names)
    init, msgs, why = probe_run(claude, args.vault, f'For each of these words: {queries}, call the ToolSearch tool once with that word '
                                'as the query and max_results 50. Then reply with the single word OK.', {}, strict=False, turns=len(names) + 2)
    if why:
        print(f'error: {why}', file=sys.stderr)
        return 1
    found = set(init.get('tools') or []) | {str(ref.get('tool_name')) for c in content_items(msgs, 'tool_result')
                                            for ref in (c.get('content') if isinstance(c.get('content'), list) else [])
                                            if isinstance(ref, dict) and ref.get('type') == 'tool_reference'}
    status = {str(s.get('name')): str(s.get('status')) for s in init.get('mcp_servers') or [] if isinstance(s, dict)}
    out = {n: {'tools': sorted(t for t in found if mcp_server(t) == connector_server(n))} for n in names}
    calls = {n: call_candidate(out[n]['tools'], connector_deny(REPO, {'connector': n})) for n in names}
    msgs, result, failed_run = [], None, None
    if any(calls.values()):
        # per connector: ToolSearch (its tool may load after init), the call, a reply
        _, msgs, failed_run = probe_run(claude, args.vault, 'Call each of these tools once, with the fewest arguments it accepts (a short '
                                        'query such as "test" where one is required), first loading any tool not loaded yet with the '
                                        'ToolSearch tool, its exact name as the query: ' + ', '.join(t for t in calls.values() if t)
                                        + '. Then reply with the single word DONE.', {}, strict=False, turns=3 * len(names) + 2,
                                        allow=[t for t in calls.values() if t])
        result = next((m for m in msgs if m.get('type') == 'result'), None)
    denied = {d.get('tool_use_id') for d in (result or {}).get('permission_denials') or [] if isinstance(d, dict)}
    results = {c.get('tool_use_id'): c for c in content_items(msgs, 'tool_result')}
    # connected or failed only on proof: a result of its read tool's own call, with its rule, in a run that finished (only the
    # result message lists Claude Code's refusals, so an error without it may be one)
    for n in names:
        tool, ids = calls[n], {c.get('id') for c in content_items(msgs, 'tool_use') if c.get('name') == calls[n]}
        got = [results[i] for i in ids if i in results]
        if not out[n]['tools']:
            out[n]['status'] = status.get(f'claude.ai {n}', 'not seen')
        elif not tool:
            out[n]['status'] = 'read tools not found'
        elif ids & denied:
            out[n]['status'] = 'refused by Claude Code'
        elif result and any(not c.get('is_error') for c in got):
            out[n]['status'] = 'connected'
        elif result and got:
            out[n]['status'], out[n]['why'] = 'call failed', result_text(got[0])
        else:
            out[n]['status'], out[n]['why'] = 'call not checked', unchecked(failed_run, result, ids, got)
        out[n]['checked'] = tool
    path = os.path.join(home, CONNECTORS_PROBE)
    merged = {**jload(path, {}), **out}  # read before the file is opened for writing
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(merged, fh, indent=2)
    print(json.dumps(out, indent=2))
    return 0


def probed(home, vault, server=None, connector=None):
    """(what the latest probe saw, None) when it saw the server, or the claude.ai connector with tools, connected; else (it, why not)."""
    if connector:
        seen = jload(os.path.join(home, CONNECTORS_PROBE), {}).get(connector) or {}
        status, name = seen.get('status'), f'the connector {connector}'
        status = 'connected, no call checked' if status == 'connected' and not (seen.get('tools') and seen.get('checked')) else status
    else:
        seen = jload(os.path.join(home, 'probe.json'), {})
        status, name = {s.get('name'): s.get('status') for s in seen.get('servers', [])}.get(server), server
    again = shlex.join(['python3', CONFIGURE, 'probe', '--vault', vault] + (['--connector', connector] if connector else ['--server', server]))
    if status == 'connected':
        return seen, None
    if status == 'refused by Claude Code':
        return seen, (f'Claude Code refuses {seen.get("checked")} in a report on this computer even with its rule: {name} can serve only '
                      'reports on claude.ai (add-connection --connector without --read-tools)')
    cause = f" ({seen['why']})" if seen.get('why') else ''
    return seen, (f'the probe saw {name} as {status}{cause}: run {again} once it works' if status else f'the probe has not seen {name}: run {again} first')
