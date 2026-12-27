"""The scrubber of the OpenCode plugin hides what b12_pii_scrubber.py hides: the same invented examples run through both."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from b12_pii_scrubber import scrub  # noqa: E402

Z = "z" * 60
TOKENS = ["sk-ant-" + Z, "sk-proj-" + Z, "ghp_" + Z, "github_pat_" + Z, "xoxb-" + "1" * 10 + "-" + "2" * 10 + "-" + Z, "sk-" + Z, "AKIA" + "Z" * 16,
          "aws_secret_access_key = '" + "z" * 40 + "'", "Authorization: bearer " + Z, "eyJz.eyJz." + Z, "AIza" + "z" * 35, "sk_live_" + Z, "rk_test_" + Z,
          *(f"-----BEGIN {kind}-----\nzz\n-----END {kind}-----" for kind in ("PRIVATE KEY", "RSA PRIVATE KEY", "PGP PRIVATE KEY BLOCK")),
          "postgres://user:zebra@host/app", "mongodb+srv://user:zebra@host/app"]
NAMES = ["api_key", "API-KEY", "password", "Passwd", "secret", "TOKEN", "parola", "şifre", "ŞİFRE", "ŞIFRE", "Şıfre", "sifre", "gizli anahtar", "GİZLİ ANAHTAR", "gızlı-anahtar"]
FORMS = ["{}={}", "{}: {}", "**{}:** {}", "**{}**: `{}`", "`{}`: `{}`", '{{"{}": "{}"}}', "{} = '{}'"]
VALUES = ["zebrazebra77zebra", "ZEBRA/zebra+zebra=", "kırmızıkırmızı77", "İkiİkiİkiİki77"]
PLAIN = ["The `password` field: see `docs`.", "token: short", "postgres://host/app", "upgraded to version=1.2.3", "my_password=" + "z" * 20, "Şifre politikası değişti."]
EXAMPLES = [f"Use {text} for it." for text in [*TOKENS, *(form.format(name, value) for form in FORMS for name in NAMES for value in VALUES)]] + PLAIN


def _in_the_plugin(runtime: str) -> list[str]:
    script = (f"const {{ scrubSecrets }} = await import({json.dumps((ROOT / 'plugins/opencode/src/lib/scrubber.ts').as_uri())});"
              "let text = ''; for await (const part of process.stdin) text += part;"
              "console.log(JSON.stringify(JSON.parse(text).map((example) => scrubSecrets(example))))")
    r = subprocess.run([runtime, *(["--input-type=module"] if runtime == "node" else []), "-e", script], input=json.dumps(EXAMPLES), capture_output=True, text=True, timeout=60)
    if r.returncode and "ERR_UNKNOWN_FILE_EXTENSION" in r.stderr:
        pytest.skip("this node does not read TypeScript")
    assert r.returncode == 0, r.stderr[-500:]
    return json.loads(r.stdout)


@pytest.mark.parametrize("runtime", ["bun", "node"])
def test_both_scrubbers_hide_the_same(runtime):
    if shutil.which(runtime) is None:
        pytest.skip(f"no {runtime}")
    python = [scrub(example) for example in EXAMPLES]
    assert all(("[REDACTED:" in text) == (example not in PLAIN) for example, text in zip(EXAMPLES, python))
    assert [pair for pair in zip(python, _in_the_plugin(runtime)) if pair[0] != pair[1]] == []
