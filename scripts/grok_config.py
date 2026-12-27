#!/usr/bin/env python3
"""~/.grok/config.toml for B12: the MCP server, and the plugin, which Grok loads only when it is named there.

    grok_config.py register CONFIG PYTHON SERVER DATA_DIR
    grok_config.py switch-on CONFIG PLUGIN_DIR
    grok_config.py registered CONFIG             is the server there and not switched off?
    grok_config.py is-on CONFIG PLUGIN_DIR       will Grok load the plugin?

The file belongs to the user and can hold keys. It is changed as text, so that comments and the order stay, and only
when the new text says the same as before in everything but B12. Exit codes: 0 done, or yes; 3 the user has switched
it off; 1 not done, or no. The reason is on stderr.
"""
import copy
import errno
import functools
import hashlib
import json
import os
import re
import sys
import tempfile
import tomllib

LINES = re.compile(r'[^\n]*\n|[^\n]+')   # splitlines() also cuts at characters that can stand in a comment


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
    if not os.access(path, os.W_OK):   # replacing it would work all the same
        raise PermissionError(errno.EACCES, 'the file is write-protected')
    fd, new = tempfile.mkstemp(prefix='.b12-', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        os.chmod(new, os.stat(path).st_mode & 0o777)
        os.replace(new, path)
    except BaseException:   # also Ctrl-C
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


def server(old, python, script, data_dir):
    """The table of B12. The program and the model are those of this installation, the rest stays as the user has it."""
    env = {'B12_DATA_DIR': data_dir, 'MCP_MAX_RESPONSE_CHARS': '40000', **old.get('env', {}), 'MCP_EMBEDDING_MODEL': 'BAAI/bge-m3'}
    env['B12_DATA_DIR'] = os.path.expanduser(env['B12_DATA_DIR'])   # Grok hands "~" on as it is
    return {'enabled': True, 'startup_timeout_sec': 20, 'tool_timeout_sec': 180, **old, 'command': python, 'args': [script], 'env': env}


def toml(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return '[' + ', '.join(map(toml, value)) + ']'
    if isinstance(value, dict):
        return '{ ' + ', '.join(f'{toml_key(k)} = {toml(v)}' for k, v in value.items()) + ' }'
    raise ValueError(value)   # a date


def toml_key(name):
    return name if re.fullmatch('[A-Za-z0-9_-]+', name) else json.dumps(name, ensure_ascii=False)


def register(path, python, script, data_dir):
    text = read(path)
    config = loads(text)
    entry = server(config.get('mcp_servers', {}).get('B12', {}), python, script, data_dir)
    wanted = copy.deepcopy(config)
    wanted.setdefault('mcp_servers', {})['B12'] = entry
    if wanted != config:
        write(path, with_server(text, tables(entry)), wanted)
    return 0 if registered(wanted) else 3


def tables(entry):
    return ['[mcp_servers.B12]', *(f'{toml_key(k)} = {toml(v)}' for k, v in entry.items() if k != 'env'), '',
            '[mcp_servers.B12.env]', *(f'{toml_key(k)} = {toml(v)}' for k, v in entry['env'].items())]


def with_server(text, new):
    """The text with these lines for B12, in the place of its old tables or at the end."""
    end = '\r\n' if '\r\n' in text else '\n'
    block = ''.join(f'{line}{end}' for line in new)
    mark = '\ufeff' if text.startswith('\ufeff') else ''   # stays the first character, also when B12 comes first
    # Comments and empty lines below the old tables belong to what comes next.
    lines, below, place, in_b12 = [], [], None, False
    for line in LINES.findall(text.removeprefix(mark)):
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
    if before and not before.endswith('\n'):
        before += end
    if before.strip('\r\n') and not before.endswith(end * 2):
        before += end
    if after and not after.startswith(end):
        block += end
    return mark + before + block + after


def plugin_state(config, folder):
    """'on', 'off' or 'missing' for the plugin in this folder. Under /plugins, Grok writes an id instead of the name."""
    known = {'b12', f"user/{hashlib.sha256(os.path.realpath(folder).encode()).hexdigest()[:8]}/b12"}
    plugins = config.get('plugins', {})
    if known.intersection(plugins.get('disabled', [])):
        return 'off'
    return 'on' if known.intersection(plugins.get('enabled', [])) else 'missing'


def registered(config):
    """`grok mcp disable B12` writes both, the list and the key."""
    entry = config.get('mcp_servers', {}).get('B12')
    return isinstance(entry, dict) and entry.get('enabled') is not False and 'B12' not in config.get('disabled_mcp_servers', [])


def switch_on(path, folder):
    text = read(path)
    config = loads(text)
    state = plugin_state(config, folder)
    if state != 'missing':
        return 3 if state == 'off' else 0
    enabled = config.get('plugins', {}).get('enabled', [])
    end = '\r\n' if '\r\n' in text else '\n'
    lines = LINES.findall(text)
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


def says_why(main):
    """A reason on stderr and exit code 1 for a file that cannot be read or changed."""
    @functools.wraps(main)
    def guarded(what, path, *more):
        try:
            return main(what, path, *more)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            print(f'{path}: {error}', file=sys.stderr)
        except (AttributeError, RecursionError, TypeError, ValueError):   # a value of another kind, such as enabled = "all"
            print(f'{path} is written in a form that is not known here; nothing was changed', file=sys.stderr)
        return 1
    return guarded


@says_why
def main(what, path, *more):
    if what == 'register':
        return register(path, *more)
    if what == 'switch-on':
        return switch_on(path, *more)
    config = loads(read(path))
    if what == 'registered':
        return 0 if registered(config) else 1
    return {'on': 0, 'off': 3}.get(plugin_state(config, *more), 1)


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
