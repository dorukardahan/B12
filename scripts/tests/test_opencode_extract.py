"""opencode_extract.py gives the OpenCode plugin the same whole statements as the other hooks."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "opencode_extract.py"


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
    # The cut at 4,000 characters falls into the key: half of it would look like no key any more.
    key = "ghp_" + "a1B2" * 10
    opening = "The upload page shows the new columns. " * 101
    [[found]] = _run([f"We decided to rotate the key {key} today. {opening}{key}"])
    assert found["content"] == "We decided to rotate the key [REDACTED:github_pat] today."


def test_recited_session_summary_is_skipped():
    assert _run(["# Session Summary\n\n## Decisions Made\n- We decided to keep the parser in a worker thread."]) == [[]]


def test_no_statement_of_a_long_reply_is_dropped():
    decisions = [f"We decided to give room {n} of the museum its own colour on the plan." for n in range(24)]
    assert [s["content"] for s in _run(["\n\n".join(decisions)])[0]] == decisions


def test_no_texts():
    assert _run([]) == []


def test_broken_input_fails_loudly():
    done = subprocess.run([sys.executable, str(SCRIPT)], input=b"not json", capture_output=True, timeout=30)
    assert done.returncode != 0 and not done.stdout and done.stderr
