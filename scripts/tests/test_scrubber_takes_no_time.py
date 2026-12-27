"""No text keeps the scrubber busy.

A rule that can read a row of signs in more than one way tries all of them when the row does not fit in the end, and the
time doubles with every sign. The hooks and the server run the scrubber on everything that is stored, so one such text
stopped the end of a session, or the server for all sessions. The texts here are not written by hand: they come from the
structure of the rules. For each place where something may repeat, also inside of a condition, a text leads there, repeats
it up to 5,000 characters long and ends with something that does not fit. Others repeat the beginning of a rule, since each
beginning may read far ahead.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

try:
    from re import _constants as ops, _parser as parser
except ImportError:   # before Python 3.11
    import sre_constants as ops
    import sre_parse as parser

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import b12_pii_scrubber as scrubber  # noqa: E402

HEADER = "-----BEGIN " + "PRIVATE KEY-----"
STEPS = ("_END_LINE", "_BEGINS", "_NEARBY", "_LONG", "_NEXT_PART", "_LAST", "_ALONE")   # of _key_length
RULES = [rule for _, rule in scrubber._PATTERNS] + [getattr(scrubber, name) for name in STEPS]
SIGNS = "abcxyzABCXYZ0123456789" * 3 + " \t\n'\"`\\/+=-_.,;:!?@#$%^&*()[]{}<>|~"
SPACE = {ops.CATEGORY_DIGIT: "0123456789", ops.CATEGORY_SPACE: " \t\n", ops.CATEGORY_WORD: "abzABZ019_"}
TOKENS = ["0123456789", "0", "ABCDEF0123456789", "ABCXYZ0123456789", "abcdef0123456789", "abcxyz", "ABCXYZ", "abcXYZ", "abcXYZ0123456789+/", "aB1", "a1", "A1", "01-_", "a/", "a0/.", "+/=", "=", " \n", "\\n", "'\" ", "([{<>}])", "$_{}", "a(,) ", "&=a", "a:1,", "* a"]
NAMES = ["", "", "report_", "AB", "token = ", "password: ", "secret=", "DB_PASS=", "The password is ", '"token":"', "seed phrase: ", "curl -u a:", "Authorization: Basic ", "Bearer ", "https://a:"]
AROUND = ["{}", HEADER + "\n{}", HEADER + " is in the file {}", HEADER + "\nMC4CAQAwBQYDK2VwBCIEIaB3dE7hJkL9nPq2s\n{}", HEADER + "\\n{}"]
ENDS = ["", "", "!", " ", "<", "\n", "x", "Z", "9", '"', ")", "]", "}", "=", "-", "..."]
AHEAD = (ops.ASSERT, ops.ASSERT_NOT)
REPEATS = (ops.MAX_REPEAT, ops.MIN_REPEAT)


class Writer:
    """Texts that follow a rule up to one place where something repeats."""

    def __init__(self, seed: int):
        self.random = random.Random(seed)

    def inside(self, part) -> list:
        for op, value in part:
            if op in REPEATS:
                yield value[2], value[1]
                yield from self.inside(value[2])
            elif op is ops.SUBPATTERN:
                yield from self.inside(value[3])
            elif op is ops.BRANCH:
                for branch in value[1]:
                    yield from self.inside(branch)
            elif op in AHEAD and value[0] > 0:
                yield from self.inside(value[1])

    def holds(self, part, place) -> bool:
        return place is not None and any(found is place for found, _ in self.inside(part))

    def sign(self, items) -> str:
        out = "".join(chr(value) if op is ops.LITERAL else "".join(map(chr, range(value[0], min(value[1], value[0] + 200) + 1))) if op is ops.RANGE
                      else SPACE.get(value, "-! ") if op is ops.CATEGORY else "" for op, value in items)
        return self.random.choice([c for c in SIGNS if c not in out] or ["é"]) if items[0][0] is ops.NEGATE else self.random.choice(out)

    def write(self, part, place, size, out) -> bool:
        """True when the place was in a condition: what follows it does not matter then."""
        for op, value in part:
            if op is ops.LITERAL:
                out.append(chr(value))
            elif op in (ops.NOT_LITERAL, ops.ANY):
                out.append(self.random.choice(SIGNS))
            elif op is ops.IN:
                out.append(self.sign(value))
            elif op is ops.SUBPATTERN:
                if self.write(value[3], place, size, out):
                    return True
            elif op is ops.BRANCH:
                if self.write(self.random.choice([b for b in value[1] if self.holds(b, place)] or value[1]), place, size, out):
                    return True
            elif op in REPEATS:
                low, high, body = value
                if body is place:
                    few = [self.words(body) for _ in range(self.random.choice([1, 2, 4, 12]))]
                    length = 0
                    while length < size:
                        out.append(self.random.choice([*few, self.words(body)]) if len(few) > 4 else self.random.choice(few))
                        length += len(out[-1]) or 1
                elif self.holds(body, place):
                    out.extend(self.words(body) for _ in range(min(low, 8) - 1))
                    if self.write(body, place, size, out):
                        return True
                else:
                    out.extend(self.words(body) for _ in range(min(low, 80) + self.random.randrange(min(high - low, 3) + 1)))
            elif op in AHEAD and value[0] > 0 and self.holds(value[1], place):
                self.write(value[1], place, size, out)
                return True
        return False

    def words(self, part) -> str:
        out: list = []
        self.write(part, None, 0, out)
        return "".join(out)

    def beginning(self, tree) -> str:
        """The first signs of a text that a rule could take: "pwd=", "eyJ", "seed phrase: "."""
        words = self.words(tree)
        named = re.match(r"[a-zA-Z_ ]{2,20}?[=:]", words)
        return named[0] if named and self.random.random() < 0.7 else words[: self.random.randrange(2, 14)] or "a"


def _texts(count: int, seed: int) -> list[str]:
    writer, texts, trees = Writer(seed), [], [parser.parse(rule.pattern, rule.flags) for rule in RULES]
    places = [(tree, place) for tree in trees for place, high in writer.inside(tree) if high > 3]
    assert len(places) > 1000
    for n in range(count):
        size = writer.random.choice([12, 24, 40, 100, 400, 1500, 5000])
        if n % 5 == 1:
            again = writer.beginning(writer.random.choice(trees)) * writer.random.randrange(1, 60) + writer.random.choice(["", *ENDS, "(", ",", "\\"])
            text = again * (size // len(again) + 1)
        elif n % 5:
            out: list = []
            tree, place = places[n * 7 % len(places)]
            writer.write(tree, place, size, out)
            text = "".join(out)
        else:
            text = writer.random.choice(NAMES) + "".join(writer.random.choices(writer.random.choice(TOKENS), k=size))
        texts.append(writer.random.choice(AROUND).replace("{}", text[:5000] + writer.random.choice(ENDS), 1))
    return texts


TEXTS = _texts(3000, 7)
LIMIT = 0.5   # seconds for 5,000 characters. Here it takes a few milliseconds, and a rule with this fault would need years.


@contextmanager
def _limit(seconds: float):
    def stop(*_):
        raise TimeoutError
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _scrub_all(texts) -> tuple[list, list]:
    done, slow = [], []
    for text in texts:
        try:
            with _limit(LIMIT):
                done.append(scrubber.scrub(text))
        except TimeoutError:
            done.append(None)
            slow.append(text.replace(HEADER, "<BEGIN>")[:200])
    return done, slow


def test_no_rule_is_kept_busy():
    assert _scrub_all(TEXTS)[1] == []


@pytest.mark.parametrize("runtime", ["bun", "node"])
def test_no_rule_of_the_plugin_is_kept_busy(runtime):
    """Bun does not run for ever: it gives a rule up without a word, and the text stays as it is. So the result has to be the same, too."""
    if shutil.which(runtime) is None:
        pytest.skip(f"no {runtime}")
    script = (f"const {{ scrubSecrets }} = await import({json.dumps((ROOT / 'plugins/opencode/src/lib/scrubber.ts').as_uri())});"
              "let text = ''; for await (const part of process.stdin) text += part;"
              "console.log(JSON.stringify(JSON.parse(text).map((t) => { const start = performance.now(); return [scrubSecrets(t), performance.now() - start]; })))")
    plain = [text for text in TEXTS if text.isascii()]   # beside other letters the two languages see the end of a word differently
    python, slow = _scrub_all(plain)
    assert slow == []
    r = subprocess.run([runtime, *(["--input-type=module"] if runtime == "node" else []), "-e", script], input=json.dumps(plain), capture_output=True, text=True, timeout=120)
    if r.returncode and "ERR_UNKNOWN_FILE_EXTENSION" in r.stderr:
        pytest.skip("this node does not read TypeScript")
    assert r.returncode == 0, r.stderr[-500:]
    plugin = json.loads(r.stdout)
    assert [text[:200] for text, (_, ms) in zip(plain, plugin) if ms > LIMIT * 1000] == []
    assert [text[:200] for text, one, (other, _) in zip(plain, python, plugin) if one != other] == []


def test_the_time_grows_with_the_length_and_not_faster():
    rows = [again * (2500 // len(again)) for again in ("pwd=", "pwd=" * 15 + "(", "password=" * 20 + ",", "token=" * 10 + "'", "eyJ-", "eyJ", "curl -u ", "secret token ", "Basic ", "https://a:")]
    for text in (*rows, "Zebra" + "7" * 5000 + "x", "AB" + "0123456789" * 500 + "cd", "".join(f"ZB{n}" for n in range(1000)), "Zebra7" * 900 + "!", "aB3" * 1700, "token=" + "a.b(" * 1200, "secret" * 900):
        times = []
        for times_as_long in (1, 8):
            body = f"{HEADER}\n" + "".join([text] * times_as_long)
            with _limit(20):
                times.append(min(_seconds(body) for _ in range(3)))
        assert times[1] < 8 * 4 * max(times[0], 0.002), (text[:20], times)


def _seconds(text: str) -> float:
    start = time.process_time()
    scrubber.scrub(text)
    return time.process_time() - start


def test_a_long_name_is_not_read_in_full_for_each_value():
    """The names of the fields around a value count too, and the metadata of a memory can hold a long list."""
    with _limit(5):
        assert scrubber.scrub_all({("pwd=" * 50 + "(") * 12 + " password": ["zebra", "hunter2x"] * 300}).popitem()[1][:2] == ["zebra", "[REDACTED:generic]"]
