"""Guards for hook watchdogs holding the host's stdout pipe open.

A watchdog started as `( sleep N && ... ) &` inherits the hook's stdout. The
hook's EXIT trap kills the watchdog subshell but not its `sleep` child, so the
orphaned `sleep` keeps the pipe's write end open and the host sees EOF only when
the timer expires. Claude Code refuses hook output that injects context when
stdout goes quiet before EOF, so surfaced memories were silently dropped.
Every watchdog must detach from the hook's stdio.
"""
from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "hooks"


def _run_with_sync_watchdog(cap: str, body: str, tmp_path: Path) -> tuple[float, float, bytes]:
    script = (
        f'export B12_DATA_DIR="{tmp_path}"; '
        f'. "{HOOKS / "_b12_common.sh"}"; '
        f"b12_sync_watchdog {cap} test; {body}"
    )
    start = time.monotonic()
    proc = subprocess.Popen(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    proc.wait(timeout=10)
    exited = time.monotonic() - start
    assert proc.stdout is not None
    out = proc.stdout.read()
    eof = time.monotonic() - start
    return exited, eof, out


def test_sync_watchdog_releases_stdout_at_exit(tmp_path):
    # The 0.1 s of work lets the watchdog fork its `sleep` before the hook exits,
    # which is what happens in real hooks.
    payload = '{"hookSpecificOutput":{"additionalContext":"x"}}'
    exited, eof, out = _run_with_sync_watchdog(
        "2.0", f"sleep 0.1; b12_mark_output_emitted; echo '{payload}'; exit 0", tmp_path
    )
    assert out.strip() == payload.encode()
    assert eof - exited < 0.5, f"stdout EOF {eof:.2f}s vs exit {exited:.2f}s: watchdog held the pipe"


def test_sync_watchdog_still_emits_fallback_when_cap_fires(tmp_path):
    exited, _eof, out = _run_with_sync_watchdog("0.3", "sleep 3; echo late", tmp_path)
    assert out.strip() == b"{}"
    assert exited < 2.0, f"cap did not fire: hook ran {exited:.2f}s"
    log = tmp_path / "memory-logs" / "sync-cap-hits.jsonl"
    assert log.exists() and '"label":"test"' in log.read_text()


def test_codex_post_tool_lets_go_of_its_output(tmp_path, hook_env):
    done = tmp_path / "done"
    stand_ins = {"python3": f'sleep 2; touch "{done}"', "cat": 'echo "cat: broken" >&2; exec /bin/cat "$@"'}
    for name, script in stand_ins.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{script}\n")
        (tmp_path / name).chmod(0o755)
    env = {**hook_env, "PATH": f"{tmp_path}:{hook_env['PATH']}"}
    deadline = time.monotonic() + 20
    # The second data folder cannot be made, so there is no log either.
    for data in (hook_env["B12_DATA_DIR"], str(tmp_path / "cat")):
        done.unlink(missing_ok=True)
        r = subprocess.run(["bash", str(HOOKS / "memory-codex-post-tool.sh")], env={**env, "B12_DATA_DIR": data},
                           input='{"tool_name":"shell"}', capture_output=True, text=True, timeout=10)
        assert not done.exists(), "the pipes stayed open until the background work ended"
        assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
        while not done.exists():
            assert time.monotonic() < deadline, "the background work never ran"
            time.sleep(0.05)
    assert "cat: broken" in (Path(hook_env["B12_DATA_DIR"]) / "memory-logs" / "codex-hook-errors.log").read_text()


# The guard below reads a hook the way the shell does: into jobs, their
# commands, and the jobs inside groups, compound commands and substitutions.
# It then follows the file descriptors through them. One that still points at
# the hook's own output ("hook") when a job goes to the background is a leak.
# So is the copy ("saved") that bash keeps of an fd while a redirected group
# runs in the current shell: a program started from there drops it, a forked
# shell does not. Text the reader cannot follow is an error, not silence.
# Not modelled, so missed: coproc, `exec {fd}>`, `time a &`, commands inside a
# heredoc body or in the quoted code of trap, eval and `bash -c`, a function
# called with other fds than it was defined with, and the shell of a `<( )` or
# `>( )` that a foreground command leaves behind (only its commands are judged).
# Reported, though harmless: `( a ) &` where only the shell would hold an fd, a
# background group that detaches itself with `exec`, and a job that ends first.

_CLOSING = {"(": r"\)", "{": r"\}", "if": "fi", "case": "esac"}
_CLOSING.update(dict.fromkeys(("for", "select", "while", "until"), "done"))
_HOOK_FDS = {1: "hook", 2: "hook"}
_COPIES = {"/dev/stdout": "&1", "/dev/stderr": "&2", **{f"/dev/fd/{n}": f"&{n}" for n in range(10)}}
# Words that may run in the shell itself: a function of _b12_common.sh, or a variable that names one.
_IN_SHELL = re.compile(r'"?\$|_?b12_|(?:eval|source|\.)$')


@dataclass
class _Command:
    words: list = field(default_factory=list)  # of a group: what opens it
    redirections: list = field(default_factory=list)  # (fd, operator, "&" or "", target)
    body: list = field(default_factory=list)  # the jobs of a group
    substitutions: list = field(default_factory=list)  # ("$", "<" or ">", its jobs)


class _Reader:
    def __init__(self, text: str):
        self.text, self.pos, self.heredocs = text, 0, []
        self.functions = set()

    def take(self, pattern: str):
        match = re.compile(pattern).match(self.text, self.pos)
        if match:
            self.pos = match.end()
        return match

    def blank(self):
        self.take(r"(?:[ \t]|\\\n)*(?:#.*)?")

    def gap(self) -> bool:
        """Past blanks and line ends, and the heredoc bodies that start there."""
        start = self.pos
        self.blank()
        while self.take(r"\n"):
            while self.heredocs:
                self.take(rf"(?ms).*?^\t*{re.escape(self.heredocs.pop(0))}$")
            self.blank()
        return self.pos > start

    def jobs(self, end: str = r"\Z") -> list:
        jobs, pattern = [], end == "esac"
        while True:
            while self.gap() or self.take(r";(?![;&])|(?:then|do|else|elif)(?=\s)"):
                pass
            if self.take(r";[;&]+"):
                pattern = True
            elif self.take(rf"{end}(?:(?<=\))|(?![\w=]))"):
                return jobs
            elif pattern:
                self.take(r"\(")
                self.skip(r"\)", _Command())
                pattern = False
            else:
                jobs.append(self.job())

    def job(self) -> tuple:
        """Its source, whether it runs in the background, and its commands,
        each with the operator that ties it to the next one."""
        start, commands, operator = self.pos, [], True
        while operator:
            self.gap()
            command = self.command()
            operator = self.take(r"\|\||&&|\|&?")
            commands.append((command, operator and operator[0]))
        background = bool(self.take("&"))
        if self.pos == start:
            raise ValueError(f"cannot read the shell text at {self.text[start:start + 60]!r}")
        return " ".join(self.text[start : self.pos].split()), background, commands

    def command(self) -> _Command:
        command = _Command()
        while True:
            self.blank()
            if heredoc := self.take(r"\d*<<(?!<)-?[ \t]*(['\"\\]?)([\w-]+)['\"]?"):
                self.heredocs.append(heredoc[2])
            elif found := self.take(r"(\d*|&(?=>))(<<<|<>|>>|>\||[<>](?!\())(&?)[ \t]*"):
                command.redirections.append((*found.groups(), self.word(command)))
            elif not command.words and self.take(r"(?:!|time)(?=\s)"):
                pass
            elif not command.words and (closer := self.take(r"(?:\}|fi|done|esac)(?![\w=])")):
                raise ValueError(f"{closer[0]!r} closes nothing before {self.text[self.pos:self.pos + 60]!r}")
            elif not command.words and self.take(r"\(\("):
                self.skip(r"\)\)", command)
                command.words.append("((")
            elif not command.words and self.take(r"\[\[(?=\s)"):
                self.skip(r"\s\]\]", command)
                command.words.append("[[")
            elif (not command.words or command.words[-1] == "()") and (
                opening := self.take(r"\(|(?:\{|if|case|for|select|while|until)(?=\s)")
            ):
                command.words.append(opening[0])
                if opening[0] == "case":
                    self.blank()
                    self.word(command)
                    self.take(r"\s+in\b")
                command.body = self.jobs(_CLOSING[opening[0]])
            elif not command.words and self.take(r"function\s"):
                command.words.append(self.word(command))
                self.take(r"[ \t]*(\([ \t]*\))?\s*")
                command.words.append("()")
                self.functions.add(command.words[0])
            elif len(command.words) == 1 and self.take(r"\([ \t]*\)\s*"):
                command.words.append("()")
                self.functions.add(command.words[0])
            elif word := self.word(command):
                command.words.append(word)
            else:
                return command

    def word(self, command: _Command) -> str:
        start = self.pos
        while True:
            if self.take(r"""(?s)\\.|\$'(?:\\.|[^'\\])*'|'[^']*'"""):
                pass
            elif self.take('"'):
                self.skip('"', command, quoted=True)
            elif process := self.take(r"([<>])\("):
                command.substitutions.append((process[1], self.jobs(r"\)")))
            elif self.take(r"(?<==)\("):  # an array
                while not self.take(r"\)"):
                    if not (self.gap() or self.word(command)):
                        raise ValueError(f"cannot read the array at {self.text[start:start + 60]!r}")
            elif not (self.expansion(command) or self.take(r"""[^\s;&|<>()'"`\\$=]+|[$=]""")):
                return self.text[start : self.pos]

    def expansion(self, command: _Command, quoted: bool = False) -> bool:
        if self.take(r"\$\(\("):
            self.skip(r"\)\)", command)
        elif self.take(r"\$\("):
            command.substitutions.append(("$", self.jobs(r"\)")))
        elif self.take(r"\$\{"):
            self.skip(r"\}", command, quoted)
        elif backticks := self.take(r"(?s)`((?:\\.|[^`\\])*)`"):
            command.substitutions.append(("$", _Reader(backticks[1]).jobs()))
        else:
            return False
        return True

    def skip(self, end: str, command: _Command, quoted: bool = False):
        """Past `end`, through text in which only the substitutions run."""
        while not self.take(end):
            if self.take('"'):
                self.skip('"', command, quoted=True)
            elif end.startswith(r"\)") and self.take(r"\("):
                self.skip(r"\)", command)
            elif not (
                self.expansion(command, quoted)
                or not quoted and self.take("'[^']*'")
                or self.take(r"(?s)\\.|.")
            ):
                raise ValueError(f"the shell text ends before {end}")


def _redirect(redirections: list, fds: dict) -> dict:
    """The fds after the redirections, applied left to right as the shell
    does: `2>&1 >/dev/null` leaves fd 2 on whatever fd 1 was."""
    fds = dict(fds)
    for fd, operator, dup, target in redirections:
        fd = fd or ("0" if operator[0] == "<" else "1")
        target = _COPIES.get(target.strip("\"'"), dup + target)
        copied = re.fullmatch(r"&(\d*)(-?)", target)
        if dup and not copied:  # `>&file` is `&>file`
            if fd != "1" or re.search(r"[$`]", target):
                raise ValueError(f"cannot tell where {fd}{operator}{target} points")
            fd = "&"
        value = "file" if not copied else fds.get(int(copied[1]), "other") if copied[1] else "closed"
        fds.update(dict.fromkeys((1, 2) if fd == "&" else (int(fd),), value))
        if copied and all(copied.groups()):  # `3>&1-` moves the fd
            fds[int(copied[1])] = "closed"
    return fds


def _follow(jobs: list, fds: dict, leaks: list, functions: set, background: bool = False) -> dict:
    """Adds the source of every background job that holds one of the hook's
    fds to `leaks`, and returns the fds that `exec` leaves behind."""
    for source, own_background, commands in jobs:
        detached = background or own_background
        operators = {operator for _, operator in commands}
        piped = operators & {"|", "|&"}
        if own_background and operators & {"&&", "||"} and {"hook", "saved"} & set(fds.values()):
            leaks.append(source)  # the shell that runs the list holds them
            continue
        for i, (command, operator) in enumerate(commands):
            pipe = {"|": {1: "pipe"}, "|&": {1: "pipe", 2: "pipe"}}.get(operator, {})
            before = {**fds, **pipe}
            after = _redirect(command.redirections, before)
            current_shell = not own_background and not piped and command.words[-1:] != ["("]
            if command.body and current_shell:  # bash copies what it replaces, from fd 3 on for programs too
                replaced = _redirect(command.redirections, {})
                after.update({10 + n: "saved" if n < 3 else "hook" for n in replaced if fds.get(n) == "hook"})
            name = next((word for word in command.words if not re.match(r"\w+=", word)), "")
            forked_shell = command.body or command.substitutions or name in functions or _IN_SHELL.match(name)
            # Such a shell expands the substitutions before it redirects.
            held = {*after.values(), *(before.values() if command.substitutions else ())}
            if detached and ("hook" in held or forked_shell and "saved" in held):
                leaks.append(source)
                break
            for kind, body in command.substitutions:
                # The hook waits for the end of a `$( )`, so work left running
                # there holds it up. It does not wait for `<( )` and `>( )`.
                out = {"$": "pipe" if detached else "hook", "<": "pipe", ">": before.get(1)}[kind]
                _follow(body, {**before, 1: out}, leaks, functions, detached or kind != "$")
            after = _follow(command.body, after, leaks, functions, detached)
            if current_shell and (command.body or command.words == ["exec"]):
                if command.body:  # and puts it back
                    after.update({n: fds.get(n) for fd in replaced for n in (fd, 10 + fd)})
                certain = i == 0 and command.words[0] in ("exec", "{")
                fds = after if certain else {**after, **{n: v for n, v in fds.items() if v == "hook"}}
    return fds


def _leaking(text: str) -> list[str]:
    leaks: list[str] = []
    reader = _Reader(text)
    _follow(reader.jobs(), _HOOK_FDS, leaks, reader.functions)
    return leaks


def _hook_fds_left(redirections: str, start: dict = _HOOK_FDS) -> set[int]:
    command = _Reader(redirections).command()
    return {n for n, v in _redirect(command.redirections, start).items() if v == "hook"}


def test_redirections_apply_left_to_right():
    assert _hook_fds_left(" </dev/null >/dev/null 2>&1 3>&- ") == set()
    assert _hook_fds_left(' >> "$LOG" 2>&1 ') == set()
    assert _hook_fds_left(" &>/dev/null ") == set()
    assert _hook_fds_left(" >&- 2>&- ") == set()
    assert _hook_fds_left(" 2>&1 >/dev/null ") == {2}
    assert _hook_fds_left(" 2>/dev/null 2<&1 >/dev/null ") == {2}
    assert _hook_fds_left(" >/dev/null ") == {2}
    assert _hook_fds_left(" 2>/dev/null ") == {1}
    assert _hook_fds_left(" >&2 2>/dev/null ") == {1}
    assert _hook_fds_left(" ") == {1, 2}
    assert _hook_fds_left(" >/dev/null 2>/dev/stderr ") == {2}
    assert _hook_fds_left(' 2>"/dev/fd/1" >/dev/null ') == {2}
    assert _hook_fds_left(" &>/dev/stderr ") == {1, 2}
    assert _hook_fds_left(" >&/dev/null ") == set()
    assert _hook_fds_left(" 3>&1- ") == {2, 3}
    assert _hook_fds_left(" ", {1: "pipe", 2: "hook"}) == {2}
    assert _hook_fds_left(" 2>/dev/null ", {1: "pipe", 2: "hook"}) == set()
    assert _hook_fds_left(" ", {1: "pipe", 2: "pipe"}) == set()
    assert _hook_fds_left(" >/dev/null 2>&1 ", {1: "hook", 2: "hook", 3: "hook"}) == {3}
    assert _hook_fds_left(" >/dev/null 2>&1 3>&- ", {1: "hook", 2: "hook", 3: "hook"}) == set()


def test_leaks_follow_shell_structure():
    for line in ("cmd && other", "cmd 2>&1", "# sleep 1 &", "x=1", 'echo "a & b"', "( a; b )"):
        assert not _leaking(line)
    detached = [
        "(\nwork\n) </dev/null >/dev/null 2>&1 &",
        "{\nwork\n} >/dev/null 2>&1 &",
        '( "$@" ) >>"$_log" 2>&1 < /dev/null &',
        "( sleep 5 && kill -TERM $$ 2>/dev/null ) </dev/null >/dev/null 2>&1 &",
        'cmd >"${LOG}" 2>&1 &',
        '{ echo "$X" | bash "$B"; } >/dev/null 2>&1 &',
        "sleep 30 2>/dev/null | cat >/dev/null 2>&1 &",
        "a |& b >/dev/null 2>&1 &",
        "find . \\( -name '*.js' \\) -print > \"$raw\" 2>/dev/null &",
        "{ a && b; } >/dev/null 2>&1 &",
        "foreground; bg >/dev/null 2>&1 &",
        "slow >/dev/null 2>&1 & echo started",
        "cmd &>/dev/null &",
        '( sleep 30; echo ")" ) >/dev/null 2>&1 &',
        'cmd "a \\" & b" >/dev/null 2>&1 &',
        "( sleep 30 & echo done ) >/dev/null 2>&1",
        "x='$(sleep 30 &)'",
        'x="$(sleep 30 >/dev/null 2>&1 &)"',
        'x="$(date)"',
        'y=$(printf "%s" "$a" | jq -r . 2>/dev/null)',
        """read -r x < <(printf '%s' "$I" 2>/dev/null | jq -r . 2>/dev/null)""",
        "x=$(( a & b ))",
        "AGE=$(( $(date +%s) - $(file_mtime \"$F\") ))",
        "(( a & 1 ))",
        "x=${v:-$(date)}",
        "x=${v:-'$(sleep 30 &)'}",
    ]
    leaking = [
        '( "$@" ) 2>>"$_log" < /dev/null &',
        "( cmd >/tmp/x 2>&1; echo ) &",
        '( sleep 30; echo ")" >/dev/null 2>&1 ) &',
        "( sleep 30; echo '}' \\) >/dev/null 2>&1 ) &",
        "{ cmd >/tmp/x 2>&1; } &",
        "producer >/tmp/x | sleep 30 &",
        "sleep 30 | cat >/dev/null 2>&1 &",
        "{\nwork\n} | tee x &",
        'cmd "$(date >/tmp/x)" &',
        "a && b >/dev/null 2>&1 &",
        "a >/dev/null 2>&1 && b >/dev/null 2>&1 &",
        "a >/dev/null 2>&1 || b >/dev/null 2>&1 &",
        "quiet >/dev/null 2>&1 & loud &",
        "slow_command & echo done",
        "cmd 2>&1 >/dev/null &",
        "cmd >&2 &",
        "sleep 30 2>/dev/null 2<&1 >/dev/null &",
        "( sleep 30 & echo done )",
        "{ sleep 30 & }",
        "if true; then ( sleep 30 & ); fi",
        'x="$(sleep 30 &)"',
        "x=$(sleep 30 &)",
        "x=`sleep 30 &`",
        'echo "a $(sleep 30 & echo) b"',
        'x="$(sleep 30 >/dev/null &)"',
        "cat <(sleep 30) >/dev/null 2>&1 &",
        "cat <(sleep 30 2>/dev/null) >/dev/null 2>&1 &",
        'echo "$(sleep 30 2>/dev/null)" >/dev/null 2>&1 &',
        "read -r x < <(echo a; sleep 30)",
        "tee >(sleep 30 2>/dev/null) >/dev/null 2>&1",
        "x=${v:-$(sleep 30 &)}",
        "x=$(( $(sleep 30 &) + 1 ))",
        "x=${v:-`sleep 30 &`}",
    ]
    assert [line for line in detached if _leaking(line)] == []
    assert [line for line in leaking if not _leaking(line)] == []


def test_a_comment_ends_with_its_line():
    assert _leaking("# see C:\\\nsleep 30 &\n") == ["sleep 30 &"]


def test_a_group_is_read_with_the_fds_it_hands_to_its_body():
    detached = "(\n  sleep 30 &\n  x=$(sleep 30 &)\n) >/dev/null 2>&1 &\n"
    assert _leaking(detached) == []
    assert _leaking(detached.replace(" >/dev/null 2>&1 &\n", "\n")) == ["sleep 30 &"] * 2
    assert _leaking("{\n  sleep 30 >/dev/null 2>&1 &\n} 3>&2\n") == ["sleep 30 >/dev/null 2>&1 &"]
    for body in (
        "if a; then sleep 30 & fi",
        "for i in 1 2; do sleep 30 & done",
        "while read -r x; do sleep 30 & done < <(cat 2>/dev/null)",
        "case $x in a | b) sleep 30 & ;; (c) ls ;; esac",
        "while a; do done=1; sleep 30 & done",
        "f() { sleep 30 & }",
    ):
        assert _leaking(body) == ["sleep 30 &"]
        assert _leaking(f"{{ {body}; }} >/dev/null 2>&1") == []


def test_a_forked_shell_keeps_the_fds_that_a_redirected_group_replaced():
    # Measured with bash 3.2: how long the pipes stay open after the hook exits.
    for job in (
        "( sleep 30; echo ) &",
        "{ sleep 30; } &",
        "true && sleep 30 &",
        "sleep 30 | { cat; echo; } &",
        "for i in 1; do sleep 30; done &",
        "x=$(sleep 30) &",
        "f &",
        "X=1 f &",
        '"$f" &',
        "eval sleep 30 &",
    ):
        for group in ("{{ {}\n}}", "if a; then {}\nfi", "for i in 1; do {}\ndone", "{{ ( {}\n); }}", "g() {{ {}\n}}"):
            text = f"function f {{ sleep 30; }}\n{group.format(job)} >/dev/null 2>&1\n"
            assert _leaking(text) == [job], text
        for harmless in ("( {}\n) >/dev/null 2>&1", "{{ {}\n}} >/dev/null 2>&1 &", "exec >/dev/null 2>&1; {{ {}\n}} 2>/dev/null"):
            assert _leaking(f"f() {{ sleep 30; }}\n{harmless.format(job)}\n") == [], job
    detached = "( sleep 30; echo ) >/dev/null 2>&1 &"
    assert _leaking(f"{{ {detached} }} 2>/dev/null") == [detached]
    assert _leaking(f"{{ {detached} }} </dev/null") == []
    # From fd 3 on, a plain program inherits the copy as well.
    plain = "sleep 30 >/dev/null 2>&1 &"
    assert _leaking(f"{{ {plain} }} 2>/dev/null") == []
    assert _leaking(f"exec 3>&2; {{ {plain} }} 3>/dev/null") == [plain]


def test_exec_changes_the_fds_of_what_follows():
    job = "( work ) </dev/null >/dev/null 2>&1 &"
    assert _leaking(f"exec 3>&2; {job}") == [job]
    assert _leaking(
        f"exec 3>&2 # keep a copy of stderr\n{job}\n"
        "( work ) </dev/null >/dev/null 2>&1 3>&- &\n"
        "exec 2>>/tmp/err.log 3>&-\n"
        "( work ) >/dev/null &\n"
        f"exec 3>&2\n{job}\n"
    ) == [job]  # after `exec 2>>log`, `exec 3>&2` copies the log, not the hook's stderr
    # Only a group in the hook's own shell passes its fds on, and a condition
    # leaves the old ones possible.
    assert _leaking(f"{{ exec 3>&2; }}; {job}") == [job]
    assert _leaking(f"( exec 3>&2 ); {job}") == []
    assert _leaking("if a; then exec 2>>log; fi; work >/dev/null &") == ["work >/dev/null &"]
    # A redirected group puts back only what it redirected itself.
    assert _leaking(f"{{ exec 3>&1; }} 2>/dev/null; {job}") == [job]
    assert _leaking(f"{{ exec 3>&1; }} 3>/dev/null; {job}") == []
    assert _leaking("{ exec 2>/dev/null; } 2>/dev/null; work >/dev/null &") == ["work >/dev/null &"]


def test_continued_lines_are_joined():
    assert _leaking(
        "sleep 30 |\n  cat >/dev/null 2>&1 &\n"
        "a &&\n  b >/dev/null 2>&1 &\n"
        "cmd --flag \\\n  >/dev/null 2>&1 &\n"
        "x | \\\n  y >/dev/null 2>&1 &\n"
        "exec 3>&2\n"
        "sleep 30 |&\n  cat >/dev/null 2>&1 3>&- &\n"
    ) == [
        "sleep 30 | cat >/dev/null 2>&1 &",
        "a && b >/dev/null 2>&1 &",
        "x | \\ y >/dev/null 2>&1 &",
        "sleep 30 |& cat >/dev/null 2>&1 3>&- &",
    ]


def test_heredoc_bodies_are_not_scanned():
    heredoc = "python3 - <<'PYEOF' | wc &\nmask = flags & 0xFF  # it's\nPYEOF\n"
    assert _leaking(heredoc + "slow &\n") == ["python3 - <<'PYEOF' | wc &", "slow &"]
    assert _leaking(f"x=$({heredoc.replace(' &', '', 1)})\nslow &\n") == ["slow &"]


def test_text_the_reader_cannot_follow_is_an_error():
    for text in ("( sleep 30 &", "sleep 30 & )", 'echo "a', "if a; then b &", "x=(a", "a; } ; fi", "sleep 30 >&$fd &"):
        with pytest.raises(ValueError):
            _leaking(text)


HOOK_TEXTS = {str(path.relative_to(ROOT)): path.read_text() for path in sorted(HOOKS.rglob("*.sh"))}


def test_every_backgrounded_job_detaches_stdout():
    offenders = [
        f"{name}: " + re.sub(r"^(.{60}).*(.{60})$", r"\1 ... \2", source)
        for name, text in HOOK_TEXTS.items()
        for source in _leaking(text)
    ]
    assert not offenders, f"backgrounded job inherits the hook's output: {offenders}"


def test_the_guard_sees_every_background_job_of_the_hooks():
    redirections = r"""(?:\s*(?:\d|&)?[<>]+&?\s*(?:"[^"]*"|[\w/$-]+))*"""
    seen = 0
    for name, text in HOOK_TEXTS.items():
        for job in re.finditer(rf"(?m)^(?!\s*#).*?({redirections})\s*(?<!&)&(?: disown)?$", text):
            bare = text[: job.start(1)] + " &" + text[job.end() :]
            assert len(_leaking(bare)) == 1, f"{name}: {job[0]}"
            seen += 1
    assert seen
