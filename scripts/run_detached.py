#!/usr/bin/env python3
"""run_detached.py HOOK: starts a hook of B12 in a process session of its own and returns at once.

For hosts that stop a hook early. Grok gives the hooks of a plugin 1.5 seconds at the end of a session;
what runs in a session of its own goes on when Grok has quit. Nobody sees its errors then, so they go to
memory-logs/memory-errors.log.
"""
import os
import subprocess
import sys


def error_log():
    folder = os.path.join(os.environ.get('B12_DATA_DIR') or os.path.expanduser('~/.B12'), 'memory-logs')
    try:
        os.makedirs(folder, exist_ok=True)
        return open(os.path.join(folder, 'memory-errors.log'), 'ab')
    except OSError:
        return subprocess.DEVNULL


def main() -> int:
    hook = os.path.join(os.environ.get('B12_HOOK_DIR') or os.path.expanduser('~/.B12/hooks'), sys.argv[1])
    event = sys.stdin.buffer.read()
    try:
        child = subprocess.Popen(['bash', hook], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=error_log(), start_new_session=True)
        child.stdin.write(event)
        child.stdin.close()
    except OSError as error:   # the hook ended without reading, or there is no bash
        print(f'B12: {sys.argv[1]} did not start: {error}', file=sys.stderr)
    print('{}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
