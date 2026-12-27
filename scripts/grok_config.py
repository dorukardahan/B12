#!/usr/bin/env python3
"""~/.grok/config.toml for B12: the MCP server, and the plugin, which Grok loads only when it is named there.

    grok_config.py register CONFIG PYTHON SERVER DATA_DIR
    grok_config.py switch-on CONFIG PLUGIN_DIR
    grok_config.py registered CONFIG             is the server there and not switched off?
    grok_config.py is-on CONFIG PLUGIN_DIR       will Grok load the plugin?

The file belongs to the user and can hold keys. It is changed as text, so that comments and the order stay, and only
when the new text says the same as before in everything but B12. Exit codes: 0 done, or yes; 3 the user has switched
the plugin off; 1 not done, or no. The reason is on stderr.
"""
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
import tomllib

BLOCK = '''[mcp_servers.B12]
command = {command}
args = [{server}]
enabled = true
startup_timeout_sec = 20
tool_timeout_sec = 180

[mcp_servers.B12.env]
B12_DATA_DIR = {data_dir}
MCP_EMBEDDING_MODEL = "BAAI/bge-m3"
MCP_MAX_RESPONSE_CHARS = "40000"
'''


def loads(text):
    """The content of a config. Grok reads one with a byte order mark too."""
    return tomllib.loads(text.removeprefix('\ufeff'))


def read(path):
    with open(path, encoding='utf-8', newline='') as f:
        return f.read()


def write(path, text, wanted):
    """Puts `text` in the place of the file, or of the one a link leads to, when it says what is wanted."""
    try:
        right = loads(text) == wanted
    except tomllib.TOMLDecodeError:
        right = False
    if not right:
        sys.exit(f'{path} is written in a form that is not known here; nothing was changed')
    path = os.path.realpath(path)
    fd, new = tempfile.mkstemp(prefix='.b12-', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        os.chmod(new, os.stat(path).st_mode & 0o777)
        os.replace(new, path)
    except OSError:
        os.unlink(new)
        raise


def header(line):
    """The names in the header of a table, [mcp_servers."B12".env] or [[hooks.x]], None for every other line."""
    if not line.lstrip('\ufeff \t').startswith('['):
        return None
    try:
        table, names = loads(line), []
    except tomllib.TOMLDecodeError:
        return None
    while isinstance(table, dict) and table:
        [(name, table)] = table.items()
        names.append(name)
    return names


def register(path, python, server, data_dir):
    text = read(path)
    config = loads(text)
    end = '\r\n' if '\r\n' in text else '\n'
    block = BLOCK.format(command=json.dumps(python, ensure_ascii=False), server=json.dumps(server, ensure_ascii=False),
                         data_dir=json.dumps(data_dir, ensure_ascii=False)).replace('\n', end)
    entry = loads(block)['mcp_servers']['B12']
    if config.get('mcp_servers', {}).get('B12') == entry:
        return
    wanted = copy.deepcopy(config)
    wanted.setdefault('mcp_servers', {})['B12'] = entry
    # The old tables of B12 go. Comments and empty lines below them belong to what comes next.
    lines, below, place = [], [], None
    in_b12 = False
    for line in text.splitlines(keepends=True):
        names = header(line)
        if names is not None:
            in_b12 = names[:2] == ['mcp_servers', 'B12']
            if not in_b12:
                lines += below
            elif place is None:
                place = len(lines)
            below = []
        if not in_b12:
            lines.append(line)
        elif names is None and (not line.strip() or line.lstrip().startswith('#')):
            below.append(line)
        else:
            below = []
    lines += below
    if place is None:
        place = len(lines)
    before, after = ''.join(lines[:place]), ''.join(lines[place:])
    if before and not before.endswith(('\n', '\r')):
        before += end
    if before.strip('\ufeff\r\n') and not before.endswith(end * 2):
        before += end
    if after and not after.startswith(end):
        block += end
    write(path, before + block + after, wanted)


def plugin_state(config, folder):
    """'on', 'off' or 'missing' for the plugin in this folder. Under /plugins, Grok writes an id instead of the name."""
    known = ('b12', f"user/{hashlib.sha256(os.path.realpath(folder).encode()).hexdigest()[:8]}/b12")
    plugins = config.get('plugins', {})
    if any(name in plugins.get('disabled', []) for name in known):
        return 'off'
    return 'on' if any(name in plugins.get('enabled', []) for name in known) else 'missing'


def registered(config):
    server = config.get('mcp_servers', {}).get('B12')
    return isinstance(server, dict) and server.get('enabled') is not False


def switch_on(path, folder):
    text = read(path)
    config = loads(text)
    state = plugin_state(config, folder)
    if state != 'missing':
        return 3 if state == 'off' else 0
    enabled = config.get('plugins', {}).get('enabled', [])
    end = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    table = next((n for n, line in enumerate(lines) if header(line) == ['plugins']), None)
    if table is None:
        lines += ['' if not text or text.endswith('\n') else end, end if text else '', f'[plugins]{end}enabled = ["b12"]{end}']
    else:
        stop = next((n for n in range(table + 1, len(lines)) if header(lines[n]) is not None), len(lines))
        key = next((n for n in range(table + 1, stop) if re.match(r'\s*enabled\s*=\s*\[', lines[n])), None)
        if key is None:
            lines[table] = lines[table].rstrip('\r\n') + end
            lines.insert(table + 1, f'enabled = ["b12"]{end}')
        else:
            lines[key] = re.sub(r'=\s*\[', lambda m: m[0] + ('"b12", ' if enabled else '"b12"'), lines[key], count=1)
    wanted = copy.deepcopy(config)
    wanted.setdefault('plugins', {})['enabled'] = ['b12', *enabled]
    write(path, ''.join(lines), wanted)
    return 0


def main(what, path, *more):
    try:
        if what == 'register':
            register(path, *more)
            return 0
        if what == 'switch-on':
            return switch_on(path, *more)
        config = loads(read(path))
        if what == 'registered':
            return 0 if registered(config) else 1
        return {'on': 0, 'off': 3}.get(plugin_state(config, *more), 1)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        print(f'{path}: {error}', file=sys.stderr)
    except (AttributeError, TypeError, ValueError):   # a value of another kind, such as enabled = "all"
        print(f'{path} is written in a form that is not known here; nothing was changed', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
