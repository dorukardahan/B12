"""The scrubber of the OpenCode plugin hides what b12_pii_scrubber.py hides: the same invented examples run through both."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from b12_pii_scrubber import scrub  # noqa: E402

Z = "z" * 60
TOKENS = ["sk-ant-" + Z, "sk-proj-" + Z, "ghp_" + Z, "github_pat_" + Z, "xoxb-" + "1" * 10 + "-" + "2" * 10 + "-" + Z, "sk-" + Z, "AKIA" + "Z" * 16,
          "aws_secret_access_key = '" + "z" * 40 + "'", "Authorization: bearer " + Z, "eyJz.eyJz." + Z, "AIza" + "z" * 35, "sk_live_" + Z, "rk_test_" + Z,
          *(f"-----BEGIN {kind}-----\nzz\n-----END {kind}-----" for kind in ("PRIVATE KEY", "RSA PRIVATE KEY", "PGP PRIVATE KEY BLOCK")),
          "postgres://user:zebra@host/app", "mongodb+srv://user:zebra@host/app", "redis://:zebra@host", "https://user:zebra@host/app", "postgres://user:1234-zebra,zebra@host/app",
          "redis://:1234,zebra@localhost/0", "postgres://user:zebra'zebra@host/app", "mysql://user:zebra#zebra?zebra|zebra@host/app", "https://user:zebra'zebra@host/app",
          *(prefix + Z for prefix in ("sk-svcacct-", "sk-admin-", "gho_", "ghs_", "ghu_", "ghr_", "xoxp-", "xapp-", "xai-", "pplx-", "gsk_", "hf_", "npm_", "glpat-")),
          "1234567890:" + "z" * 35]
NAMES = ["api_key", "API-KEY", "password", "Passwd", "secret", "TOKEN", "parola", "şifre", "ŞİFRE", "ŞIFRE", "Şıfre", "sifre", "gizli anahtar", "GİZLİ ANAHTAR", "gızlı-anahtar"]
FORMS = ["{}={}", "{}: {}", "**{}:** {}", "**{}**: `{}`", "`{}`: `{}`", '{{"{}": "{}"}}', "{} = '{}'"]
VALUES = ["zebrazebra77zebra", "ZEBRA/zebra+zebra=", "kırmızıkırmızı77", "İkiİkiİkiİki77"]
LONGER_NAMES = ["DB_PASSWORD", "XAI_API_KEY", "client_secret", "ACCESS_TOKEN", "SECRET_KEY", "api-key-prod", "X-Api-Key", "myToken", "private key", "aws_access_key_id"]
WITH_A_DIGIT = ["zebra77zebra77", "ZEBRA/zebra7zebra="]
PASSWORDS = ["password", "Passwd", "passphrase", "PGPASSWORD", "DB_PASSWORD", "şifre", "ŞİFRE", "şifrem", "şifresi", "parolası", "Parolam"]
SHORT = ["hunter2", "hunter2Xy!77", "Zebra!Zebra", "kahve%42", "z7;z,z:z|z&z", "$zebra~zebra", "$zebra7", "!zebraz", "@zebraz", "+zebraz", "*zebra!z", "zebra*zebra"]
SECRETS = [(form.format(name, value), value) for names, values in ((NAMES, VALUES), (LONGER_NAMES, WITH_A_DIGIT), (PASSWORDS, SHORT)) for form in FORMS for name in names for value in values]
PLAIN = ["The `password` field: see `docs`.", "token: short", "postgres://host/app", "upgraded to version=1.2.3", "my_password=" + "z" * 20, "Şifre politikası değişti.",
         "password: required", "password: required!", "password=$DB_PASSWORD", "password=$DB_PASSWORD;", "password: !vault |", "password: &default_pw", "export PGPASSWORD=$PGPASS psql", "password: !secret db_password", "password: *default_pw", "Reset password: http://localhost:3000/reset?step=2",
         "token_expires_at: 2026-12-27T10:00:00Z", "API_KEY_ENV=OPENAI_API_KEY_V2", "secret_name: prod-db-credentials-v2", "token_model: some-model-4-5-20251101",
         '{"url":"http://localhost:3000","email":"me@example.org","ok":1}', '<a href="http://localhost:3000">me@example.org</a>', "origin=https://app.example.org:8443,contact=ops@example.org", "http://localhost:8080?mail=a@example.org", "http://localhost:3000|me@example.org",
         "{'url':'http://localhost:3000','email':'me@example.org'}", '{"url":"https://example.org","email":"me@example.org"}', "Şifre: değişti.", "password=${DB_PASSWORD}", "password: <your password>", "password=[REDACTED:generic]", "password=SHA256(HMAC(x1))",
         "input_tokens: 123456789012", "total_token_count=123456789012", "token: 128k", "tokens=32768", "secret: ~/.config/app/key1", "api_key_path=/etc/app/keys/key2026.pem", "TOKEN_FILE=/run/secrets/token2026", "`secret-key-dir`: `keys/2026/of-the-app`", "private_key_url: docs/keys2026/index.html", "SECRET_KEY = os.environ['KEY_1']",
         "https://host:8080/a@b", "http://host/a:b@c", "12:34:56 is no token", "xai-grok-build-of-december-with-a-long-name", "npm_config_minimum_release_age_of_the_project"]
EXAMPLES = [f"Use {text} for it." for text in [*TOKENS, *(text for text, _ in SECRETS)]] + PLAIN


def _in_the_plugin(runtime: str) -> list[str]:
    script = (f"const {{ scrubSecrets }} = await import({json.dumps((ROOT / 'plugins/opencode/src/lib/scrubber.ts').as_uri())});"
              "let text = ''; for await (const part of process.stdin) text += part;"
              "console.log(JSON.stringify(JSON.parse(text).map((example) => scrubSecrets(example))))")
    r = subprocess.run([runtime, *(["--input-type=module"] if runtime == "node" else []), "-e", script], input=json.dumps(EXAMPLES), capture_output=True, text=True, timeout=60)
    if r.returncode and "ERR_UNKNOWN_FILE_EXTENSION" in r.stderr:
        pytest.skip("this node does not read TypeScript")
    assert r.returncode == 0, r.stderr[-500:]
    return json.loads(r.stdout)


def test_nothing_of_the_value_is_left():
    """A password with a symbol was cut there: the first part went, the rest stayed."""
    assert [text for text, value in SECRETS if value in scrub(text) or value[-5:] in scrub(text)] == []


def test_the_rules_need_no_time_for_a_long_text_without_blanks():
    start = time.monotonic()
    for text in ("password:", "token=", "a_secret_key-", "12345678:", "http://a:", "*", " ", "`"):
        scrub("db_password=" + text * (300_000 // len(text)))
    assert time.monotonic() - start < 10


@pytest.mark.parametrize("runtime", ["bun", "node"])
def test_both_scrubbers_hide_the_same(runtime):
    if shutil.which(runtime) is None:
        pytest.skip(f"no {runtime}")
    python = [scrub(example) for example in EXAMPLES]
    assert [example for example, text in zip(EXAMPLES, python) if (text == example) != (example in PLAIN)] == []
    assert [pair for pair in zip(python, _in_the_plugin(runtime)) if pair[0] != pair[1]] == []
