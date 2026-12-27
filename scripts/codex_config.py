#!/usr/bin/env python3
"""The MCP server of B12 in ~/.codex/config.toml.

    codex_config.py register CONFIG PYTHON SERVER
    codex_config.py registered CONFIG            is the server there and not switched off?

Codex writes into this file too, so it is changed in the way grok_config.py describes, with the same exit codes.
"""
import copy
import sys

from grok_config import loads, read, registered, says_why, toml, toml_key, with_server, write


def server(old, python, script):
    """The table of B12. The program and the model are those of this installation, the rest stays as the user has it."""
    if 'url' in old:   # Codex does not start with a server that has both, a url and a command
        raise ValueError('url')
    entry = {**old, 'command': python, 'args': [script]}
    entry.setdefault('enabled', True)
    if 'startup_timeout_ms' not in old:   # the older name, which loses against the newer one
        entry.setdefault('startup_timeout_sec', 30)
    entry['env'] = {'MCP_MAX_RESPONSE_CHARS': '40000', **old.get('env', {}), 'MCP_EMBEDDING_MODEL': 'BAAI/bge-m3'}
    if 'default_tools_approval_mode' not in old:   # what the user has set for all tools counts for this one too
        tools = old.get('tools', {})
        entry['tools'] = {**tools, 'memory_store': {'approval_mode': 'auto', **tools.get('memory_store', {})}}
    return entry


def tables(names, table):
    """The lines of a table. What lies in it gets a header of its own, because Codex looks for it there."""
    below = {k: v for k, v in table.items() if isinstance(v, dict)}
    lines = [f'{toml_key(k)} = {toml(v)}' for k, v in table.items() if k not in below]
    if lines or not below:
        lines.insert(0, f"[{'.'.join(map(toml_key, names))}]")
    for name, inner in below.items():
        lines += [*([''] if lines else []), *tables([*names, name], inner)]
    return lines


def register(path, python, script):
    text = read(path)
    config = loads(text)
    entry = server(config.get('mcp_servers', {}).get('B12', {}), python, script)
    wanted = copy.deepcopy(config)
    wanted.setdefault('mcp_servers', {})['B12'] = entry
    if wanted != config:
        write(path, with_server(text, tables(['mcp_servers', 'B12'], entry)), wanted)
    return 0 if registered(wanted) else 3


@says_why
def main(what, path, *more):
    if what == 'register':
        return register(path, *more)
    return 0 if registered(loads(read(path))) else 1


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
