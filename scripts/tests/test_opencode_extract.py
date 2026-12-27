"""opencode_extract.py gives the OpenCode plugin the same whole statements as the other hooks."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "opencode_extract.py"
sys.path.insert(0, str(SCRIPT.parent))
from opencode_extract import statements  # noqa: E402


def _run(texts: list[str]) -> list[list[dict]]:
    done = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps({"texts": texts}, ensure_ascii=False).encode(),
                          capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr.decode()
    return json.loads(done.stdout)


def test_one_list_per_text_in_whole_sentences():
    english = "After the second test run we decided to keep the parser in a worker, because it blocked the page."
    turkish = "Önbelleği sunucuda tutmaya karar verdik, çünkü tarayıcı her açılışta onu siliyor."
    assert _run([f"The tests are green. {english} The page is live.", "Nothing to report.", f"Testler geçti. {turkish}"]) == [
        [{"content": english, "category": "decision", "score": 8}],
        [],
        [{"content": turkish, "category": "decision", "score": 8}],
    ]


def test_secret_is_scrubbed_before_the_text_is_cut():
    # The cut at 100,000 characters falls into the key: half of it would look like no key any more.
    key = "ghp_" + "a1B2" * 10
    opening = "The upload page shows the new columns. " * 2562
    [[found]] = _run([f"We decided to rotate the key {key} today. {opening}{key}"])
    assert found["content"] == "We decided to rotate the key [REDACTED:github_pat] today."


def test_the_end_of_a_long_reply_is_read():
    conclusion = "After all of this we decided to keep the parser in a worker, because it blocked the page."
    [[found]] = _run(["The upload page shows the new columns. " * 2000 + "\n\n" + conclusion])
    assert found["content"] == conclusion


def test_recited_session_summary_is_skipped():
    assert _run(["# Session Summary\n\n## Decisions Made\n- We decided to keep the parser in a worker thread."]) == [[]]


def test_no_statement_of_a_long_reply_is_dropped():
    decisions = [f"We decided to give room {n} of the museum its own colour on the plan." for n in range(24)]
    assert [s["content"] for s in _run(["\n\n".join(decisions)])[0]] == decisions


def test_statements_come_in_the_order_of_the_reply():
    decision = "We decided to keep the parser in a worker."
    error = "The error of the import was caused by a missing index."
    password = "We decided to use password: ZebraZebra77ZebraZebra88 for the test server only."
    blocker = "We are blocked by the missing plan of the second room."
    reply = f"{decision} {error}\n\n- {password}\n- {error[:-1]} on the server.\n\nIt is late.\n\n{blocker}\n{error}"
    found = _run([reply])[0]
    # What is said twice stands where it is said last.
    assert [s["content"] for s in found] == [decision, password.replace("ZebraZebra77ZebraZebra88", "[REDACTED:generic]"), f"{error[:-1]} on the server.", blocker, error]
    assert [s["category"] for s in found] == ["decision", "decision", "error", "blocker", "error"]


@pytest.mark.parametrize("word", ["iVBORw0KGgo" * 3000, "data:image/png;base64," + "QUJDi" * 6000, "0f1e2d3c" * 4000, '{"id":1,"ok":true},' * 4600, "a" + " " * 30_000 + "b"],
                         ids=["base64", "data URI", "hex", "JSON", "blanks"])
def test_a_very_long_word_costs_no_time(word):
    decision = "We decided to keep the picture, because it is small."
    start = time.monotonic()
    assert [s["content"] for s in statements(f"Here it is: {word} on the page. {decision}")] == [decision]
    assert time.monotonic() - start < 2


def test_no_texts():
    assert _run([]) == []


def test_broken_input_fails_loudly():
    done = subprocess.run([sys.executable, str(SCRIPT)], input=b"not json", capture_output=True, timeout=30)
    assert done.returncode != 0 and not done.stdout and done.stderr
