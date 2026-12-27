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

_WATCHDOG = re.compile(r"^\(\s*sleep\s+\S+\s*&&\s*kill\b.*\)(?P<tail>.*)&\s*$")


def test_every_inline_watchdog_detaches_stdout():
    offenders = []
    for path in sorted(HOOKS.rglob("*.sh")):
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            m = _WATCHDOG.match(line.strip())
            if m and ">/dev/null" not in m.group("tail"):
                offenders.append(f"{path.relative_to(ROOT)}:{lineno}")
    assert not offenders, f"watchdog inherits hook stdout: {offenders}"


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


# The guard below reads a hook the way the shell does: into jobs, their
# commands, and the jobs inside groups, compound commands and substitutions.
# It then follows the file descriptors through them. One that still points at
# the hook's own output ("hook") when a job goes to the background is a leak.
# Text the reader cannot follow is an error, not silence.
# It does not read what `declare -f` prints: bash leaves the inside of `$( )`
# as written there and puts the rest of a line behind its heredoc.
# Not modelled: coproc, `exec {fd}>`, commands inside a heredoc body,
# functions called after an `exec` that follows their definition, and the
# shell bash forks for `a && b &`, which holds the hook's fds itself.

_CLOSING = {"(": r"\)", "{": r"\}", "if": "fi", "case": "esac"}
_CLOSING.update(dict.fromkeys(("for", "select", "while", "until"), "done"))
_HOOK_FDS = {1: "hook", 2: "hook"}


@dataclass
class _Command:
    words: list = field(default_factory=list)  # of a group: what opens it
    redirections: list = field(default_factory=list)  # (fd, operator, "&" or "", target)
    body: list = field(default_factory=list)  # the jobs of a group
    substitutions: list = field(default_factory=list)  # ("$", "<" or ">", its jobs)


class _Reader:
    def __init__(self, text: str):
        self.text, self.pos, self.heredocs = text, 0, []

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
            elif self.take(rf"{end}(?!\w)"):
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
            elif not command.words and self.take(r"(?:!|time|function)(?=\s)"):
                pass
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
            elif len(command.words) == 1 and self.take(r"\([ \t]*\)\s*"):
                command.words.append("()")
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
        if fd == "&":
            fds[1] = fds[2] = "file"
        elif dup and target == "-":
            fds.pop(int(fd), None)
        else:
            fds[int(fd)] = fds.get(int(target), "other") if dup and target.isdigit() else "file"
    return fds


def _follow(jobs: list, fds: dict, leaks: list, background: bool = False) -> dict:
    """Adds the source of every background job that holds one of the hook's
    fds to `leaks`, and returns the fds that `exec` leaves behind."""
    for source, own_background, commands in jobs:
        detached = background or own_background
        piped = any(operator in ("|", "|&") for _, operator in commands)
        for i, (command, operator) in enumerate(commands):
            pipe = {"|": {1: "pipe"}, "|&": {1: "pipe", 2: "pipe"}}.get(operator, {})
            after = _redirect(command.redirections, {**fds, **pipe})
            if detached and "hook" in after.values():
                leaks.append(source)
                break
            for kind, body in command.substitutions:
                # The hook waits for the end of a `$( )`, so work left running
                # there holds it up. It does not wait for `<( )` and `>( )`.
                out = {"$": "pipe" if detached else "hook", "<": "pipe", ">": fds.get(1)}[kind]
                _follow(body, {**fds, 1: out}, leaks, detached or kind != "$")
            after = _follow(command.body, after, leaks, detached)
            changes = command.words == ["exec"] or command.body and not command.redirections
            if changes and not detached and not piped and command.words[0] != "(":
                certain = i == 0 and command.words[0] in ("exec", "{")
                fds = after if certain else {**after, **{n: v for n, v in fds.items() if v == "hook"}}
    return fds


def _leaking(text: str) -> list[str]:
    leaks: list[str] = []
    _follow(_Reader(text).jobs(), _HOOK_FDS, leaks)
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
        "a >/dev/null 2>&1 && b >/dev/null 2>&1 &",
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
        "cat <(sleep 30 2>/dev/null) >/dev/null 2>&1 &",
        "x=$(( a & b ))",
        "AGE=$(( $(date +%s) - $(file_mtime \"$F\") ))",
        "(( a & 1 ))",
        "x=${v:-$(date)}",
        "x=${v:-'$(sleep 30 &)'}",
    ]
    leaking = [
        '( "$@" ) 2>>"$_log" < /dev/null &',
        "( cmd >/tmp/x 2>&1 ) &",
        '( sleep 30; echo ")" >/dev/null 2>&1 ) &',
        "( sleep 30; echo '}' \\) >/dev/null 2>&1 ) &",
        "{ cmd >/tmp/x 2>&1; } &",
        "producer >/tmp/x | sleep 30 &",
        "sleep 30 | cat >/dev/null 2>&1 &",
        'echo "$X" | bash "$B" >/dev/null 2>&1 &',
        "{\nwork\n} | tee x &",
        'cmd "$(date >/tmp/x)" &',
        "a && b >/dev/null 2>&1 &",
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
        "read -r x < <(sleep 30 | jq .)",
        """read -r x < <(printf '%s' "$I" | jq -r . 2>/dev/null)""",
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
        "f() { sleep 30 & }",
    ):
        assert _leaking(body) == ["sleep 30 &"]
        assert _leaking(f"{{ {body}; }} >/dev/null 2>&1") == []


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
    for text in ("( sleep 30 &", "sleep 30 & )", 'echo "a', "if a; then b &", "x=(a"):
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
