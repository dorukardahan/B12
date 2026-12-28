"""The scrubber of the OpenCode plugin hides what b12_pii_scrubber.py hides: the same invented examples run through both."""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from b12_pii_scrubber import scrub  # noqa: E402



@pytest.fixture(autouse=True)
def _comes_to_an_end():
    """A rule that is kept busy would never come back."""
    def stop(*_):
        raise AssertionError("still busy")
    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(120)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, before)


Z = "z" * 60
TOKENS = ["sk-ant-" + Z, "sk-proj-" + Z, "ghp_" + Z, "github_pat_" + Z, "xoxb-" + "1" * 10 + "-" + "2" * 10 + "-" + Z, "sk-" + Z, "AKIA" + "Z" * 16,
          "aws_secret_access_key = '" + "z" * 40 + "'", "Authorization: bearer " + Z, "eyJz.eyJz." + Z, "AIza" + "z" * 35, "sk_live_" + Z, "rk_test_" + Z,
          *(f"-----BEGIN {kind}-----\nzz\n-----END {kind}-----" for kind in ("PRIVATE KEY", "RSA PRIVATE KEY", "PGP PRIVATE KEY BLOCK")),
          "postgres://user:zebra@host/app", "mongodb+srv://user:zebra@host/app", "redis://:zebra@host", "https://user:zebra@host/app", "postgres://user:1234-zebra,zebra@host/app",
          "redis://:1234,zebra@localhost/0", "postgres://user:zebra'zebra@host/app", "mysql://user:zebra#zebra?zebra|zebra@host/app", "https://user:zebra'zebra@host/app",
          *(prefix + Z for prefix in ("sk-svcacct-", "sk-admin-", "gho_", "ghs_", "ghu_", "ghr_", "xoxp-", "xapp-", "xai-", "pplx-", "gsk_", "hf_", "npm_", "glpat-")),
          "1234567890:" + "z" * 35,
          *(prefix + "0a" * 32 for prefix in ("sk-or-v1-", "sk-kimi-", "ntn_", "lin_api_", "dop_v1_", "whsec_", "GOCSPX-")), "sk-" + "0a" * 16, "sk_" + "0a" * 24, "SG." + "z" * 22 + "." + "z" * 43,
          "MTIz" * 6 + ".z7z-_z." + "z7" * 19, "https://hooks.slack.com/" + "services/T0ZEBRA00/B0ZEBRA00/" + "z7" * 12, "https://discord.com/api/" + "webhooks/123456789012345678/" + "z7" * 34,
          "zZ~8Q~" + "z.7-" * 8 + "zz", "Authorization: Basic " + "emVicmE6emVicmE3", "Basic " + "emVicmE6emVicmE3IQ==", *(f"-----BEGIN {kind}-----\nzz7\nzz" for kind in ("PRIVATE KEY", "OPENSSH PRIVATE KEY"))]
NAMES = ["api_key", "API-KEY", "password", "Passwd", "secret", "TOKEN", "parola", "şifre", "ŞİFRE", "ŞIFRE", "Şıfre", "sifre", "gizli anahtar", "GİZLİ ANAHTAR", "gızlı-anahtar"]
FORMS = ["{}={}", "{}: {}", "{}: *{}*", "**{}:** {}", "**{}**: `{}`", "`{}`: `{}`", '{{"{}": "{}"}}', "{} = '{}'"]
VALUES = ["zebrazebra77zebra", "ZEBRA/zebra+zebra=", "kırmızıkırmızı77", "İkiİkiİkiİki77"]
LONGER_NAMES = ["DB_PASSWORD", "XAI_API_KEY", "client_secret", "ACCESS_TOKEN", "SECRET_KEY", "api-key-prod", "X-Api-Key", "myToken", "private key", "aws_access_key_id"]
WITH_A_DIGIT = ["zebra77zebra77", "ZEBRA/zebra7zebra="]
PASSWORDS = ["password", "Passwd", "passphrase", "PGPASSWORD", "DB_PASSWORD", "şifre", "ŞİFRE", "şifrem", "şifresi", "parolası", "Parolam"]
SHORT = ["hunter2", "hunter2Xy!77", "Zebra!Zebra", "kahve%42", "z7;z,z:z|z&z", "$zebra~zebra", "$zebra7", "!zebraz", "@zebraz", "+zebraz", "*zebra!z", "zebra*zebra"]
RANDOM = random.Random(7)


def _made_of(characters: str, length: int) -> str:
    return "".join(RANDOM.choice(characters) for _ in range(length))


SMALL = "abcdefghijklmnopqrstuvwxyz0123456789"
DJANGO = ["z7" + _made_of(SMALL + "!@#$%^&*(-_=+)", 48) for _ in range(40)]
AZURE = [_made_of(SMALL, 3) + "8Q~" + _made_of(SMALL + "_.-~", 33) + "z" for _ in range(20)]
BRACKETS = ["z7" + _made_of(SMALL + "()[]{}<>", 12) + "7z" for _ in range(40)] + ["zebra(zebra", "z7(zebra)z", "[z7zebraz", "{zebra77", "zebra7>z<", "zebra77)"]
KEY_NAMES = ["SECRET_KEY", "client_secret", "ACCESS_TOKEN", "private_key", "api-key", "aws_access_key", "gizli anahtar"]
SHORT_KEYS = ["ab12cd34", "Xy7Pq2Lm9", "zebra+zebra", "z7,zebra;z"]
PASS_NAMES = ["DB_PASS", "--db-pass", "pwd", "MYSQL_PWD"]
WITH_A_QUOTE = ["zebra'zebra7", 'z7"zebra', "zebra`7'z\"z"]
SECRETS = [(form.format(name, value), value) for names, values in ((NAMES, VALUES), (LONGER_NAMES, WITH_A_DIGIT), (PASSWORDS, SHORT), (PASS_NAMES, ["hunter2", "Zebra!Zebra"]), (KEY_NAMES, DJANGO + AZURE + SHORT_KEYS),
                                                                  ([*PASSWORDS, "DB_PASS", *KEY_NAMES], BRACKETS), (["password", "DB_PASS", "client_secret"], WITH_A_QUOTE)) for form in FORMS for name in names for value in values]
IN_A_SENTENCE = ["The password is {}", "password is now {}", "The password of the staging server is {}", "The passphrase for host.example.org is `{}`", "kullanıcı adı admin, şifresi {}", "ŞİFRE {}", "Sunucunun parolası '{}'", "parola {}",
                 "The password of the server is {} for now", "Sunucunun şifresi {} olarak ayarlandı",
                 "curl -u admin:{} https://example.org", "curl -s https://example.org \\\n  --user 'admin:{}'", 'curl "https://example.org/?a=1&&b=2" -u :{}', '{{"cmd":"curl -u \\"admin:{}\\" https://example.org"}}']
SECRETS += [(form.format(value), value) for form in IN_A_SENTENCE for value in ["Zebra2026!x", "zebra7zebra7", "Zebra#7(zebra", "zebra2026", "zeBr7aZe", "zebraz-Zebra7-zebraz"]]
HEX_NAMES = ["özel anahtarı: {}", "Özel Anahtar = {}", "ÖZEL ANAHTARIM: {}", "ozel anahtari {}", "özel anahtarınız: `{}`", "private key: {}", "Private key is {}", '"privateKey": "{}"']
SECRETS += [(form.format(value), value) for form in HEX_NAMES for value in ["0x" + "0a" * 32, "Bc" * 32]]
SEED = "zebra tiger maple ocean river candle basket window garden silver rocket anchor".split()
PHRASES = [" ".join(SEED), " ".join(SEED * 2), ", ".join(SEED), "\n".join(f"{n}. {word}" for n, word in enumerate(SEED, 1)), "- " + "\n- ".join(SEED), '", "'.join(SEED), '\\", \\"'.join(SEED)]
SECRETS += [(form.format(phrase), phrase) for form in ["seed phrase: {}", "The recovery phrase is {}", "Secret phrase:\n{}", "seed_phrase: >\n  {}", "Kurtarma ifadesi: {}", 'MNEMONIC="{}"', '{{"mnemonic": ["{}"]}}', "Kurtarma kelimeleri: {}", "GİZLİ KELİMELER: {}"] for phrase in PHRASES]
# A private key without its last line, written in many ways, and a sentence that only names the first line of one
HEADER, ROWS = "-----BEGIN " + "PRIVATE KEY-----", ["MIIEvQIBADAN" + _made_of(SMALL + SMALL.upper(), 48) + "zeB7", *(_made_of(SMALL + SMALL.upper(), 60) + "zeB7" for _ in range(2)), "zeB7zebra="]
JOINTS = ["\n", "\r\n", "\\n", "\\\\n", "\n    ", "\n> ", "\n| ", "\n+", "\n-", "\n- ", '\\n" +\n  "', '", "', " ", "|", "%0A", "\n12:", "\n2026-12-27T10:00:00Z app: ", "$\n", "'\necho '", '\\n"}\n{"log":"', "\\/", "\\u002B", "%2B"]
SECRETS += [(f"{HEADER}{first}{joint}{joint.join(ROWS)}{behind}", ROWS[-1]) for joint in JOINTS for first in ("", "\nVersion: GnuPG v2\n", " (the old one)") for behind in ("", "...", "\nThe next line.", '"}')]
SECRETS += [(f"{HEADER}\n{ROWS[0]}" + "".join(between + row for row in ROWS[:3] * (250_000 // 3 // len(between + ROWS[0]))), ROWS[1])
            for between in ("\n", '"}\n{"ctx":"' + "the reader waits " * 70 + '","msg":"', "\nthe reader calls scrubPrivateKeyBlock2 and waits" * 20 + "\n", '\n  "integrity": "sha512-' + "aB3dE/7hJ+" * 8 + 'zebra=="' * 9 + "\n")]
SENTENCES = [f"{HEADER}{behind}" for behind in (" is the first line.", "\nThis file was empty.", " satırı yok.\n\n## Dosyalar\n- a2.py", '", "a": "b c"}', "\n\nReader\n\nIt stops there.", " is missing.\n- The contract 0x" + "a1B2c3D4e5" * 4 + " is live.\n- See https://example.org/Zebra/Reader2/commit/" + "0a1b2c3d4e" * 4, "\\nIt was empty.\\n## Files\\n- a2.py")]
ADDRESS = "0x" + "a1B2c3D4e5" * 4
SECRETS += [(f"{name}: {value}", value) for name in ("Token", "Secret", "API key", "private_key") for value in (ADDRESS[:-1] + "zebra", ADDRESS + "f7f7", "0x" + "0a" * 32)]
SECRETS += [(form.format(name, ADDRESS), ADDRESS) for name in ("Secret", "client_secret", "API key", "private_key", "secret_token", "SECRET_ACCESS_TOKEN", "token_secret") for form in ("{}: {}", "{}={}", "{}: [{}](https://example.org/a)", "> 1 | {}: {}\n> 2 | zebra")]
MANY_DIGITS = ["Zebra" + "7" * 40 + "x", *(hashlib.sha256(f"zebra {n}".encode()).hexdigest().upper() for n in range(40)), "ZB" + "0" * 40 + "zb", "ZebraBackup202612280120001234567894711Z.tar"]
SENTENCES += [f"{HEADER}\n{token}\n{HEADER}\n{ROWS[0]}\n{token}\n{ROWS[1]}" for token in MANY_DIGITS]
PLAIN = [*(form.format(ADDRESS) for form in ("Token: {}", "token={}", "**Token:** `{}`", '{{"token": "{}", "n": 1}}', "Token: [{}](https://example.org/a)", "https://example.org/?token={}&chain=1", "ZEBRA_TOKEN={}", "token_address: {}")), "secret_token=settings.webhook_secret", "private_token=self.private_token", "secret: *default_secret", "API_KEY: *key2, next: 1",
         "The `password` field: see `docs`.", "token: short", "postgres://host/app", "upgraded to version=1.2.3", "my_password=" + "z" * 20, "Şifre politikası değişti.",
         "password: required", "password: required!", "password=$DB_PASSWORD", "password=$DB_PASSWORD;", "password: !vault |", "password: &default_pw", "export PGPASSWORD=$PGPASS psql", "password: !secret db_password", "password: *default_pw", "Reset password: http://localhost:3000/reset?step=2",
         "token_expires_at: 2026-12-27T10:00:00Z", "API_KEY_ENV=OPENAI_API_KEY_V2", "secret_name: prod-db-credentials-v2", "token_model: some-model-4-5-20251101",
         '{"url":"http://localhost:3000","email":"me@example.org","ok":1}', '<a href="http://localhost:3000">me@example.org</a>', "origin=https://app.example.org:8443,contact=ops@example.org", "http://localhost:8080?mail=a@example.org", "http://localhost:3000|me@example.org",
         "{'url':'http://localhost:3000','email':'me@example.org'}", '{"url":"https://example.org","email":"me@example.org"}', "Şifre: değişti.", "password=${DB_PASSWORD}", "password: <your password>", "password=[REDACTED:generic]", "password=SHA256(HMAC(x1))",
         "input_tokens: 123456789012", "total_token_count=123456789012", "token: 128k", "tokens=32768", "secret: ~/.config/app/key1", "api_key_path=/etc/app/keys/key2026.pem", "TOKEN_FILE=/run/secrets/token2026", "`secret-key-dir`: `keys/2026/of-the-app`", "private_key_url: docs/keys2026/index.html", "SECRET_KEY = os.environ['KEY_1']",
         "https://host:8080/a@b", "http://host/a:b@c", "12:34:56 is no token", "xai-grok-build-of-december-with-a-long-name", "npm_config_minimum_release_age_of_the_project",
         "sk-learn and scikit-learn", "sg.team.name", "SG.team.name", "whsec_test", "Basic authentication", "basic HTML5", "Authorization: Basic authentication", "Authorization: Basic BASE64_VALUE", "Basic Introduction to JavaScript2", "Basic Documentation/GuideForBeginners2", "docker run -u 1000:1000", "curl -u admin:$ADMIN_PASS https://example.org", "https://hooks.slack.com/services/...",
         "Input token: $2.50/1M, output token: $10.00/1M", "output token: $15/MTok", "cached token: 0.30$/1M", "first_token: 230ms(p50)", "max token: 128K+16K", "SSH private key: ~/.ssh/id_ed25519", "private key: id_ed25519", "curl localhost:8080/health; docker run -u 1000:1000 app",
         "curl it, then docker run -u 1000:1000 app", "render_pass: GBuffer2", "multi-pass: encoder2 then decoder2", "all_pass=sum(x1)/len(x1)", "pwd=src/app1", "recovery phrase: users must write down their words before they can continue using this wallet",
         "seed phrase: store only offline, never paste into chat, never take photos, always verify twice", "PASS: 1628", "pass: 12/12", "first-pass: 120/128", "second_pass: 12.5ms", "--- PASS: TestZebra2 (0.01s)", "PWD=/home/me/app2", "OLDPWD=/home/me/app2", "OLDPWD=zebra-2-zebra", "pwd=$(pwd)", "PWD=$HOME/app2",
         "The password is 12 characters long", "The password is required", "password is at least 8 characters", "The password is in 1Password", "The password is base64 encoded", "password is SHA256 hashed", "The password is SHA256.", "password is a 12-character string", "The password is 16characters.", "The password is get_token(1)", "password is $DB_PASSWORD_2", "The password is <your-password-1>",
         "şifresi 3 kez yanlış girildi", "şifresi 90 günde bir değişir", "şifre 2FA ile korunuyor", "Şifresi 1Password'de duruyor", "şifre user1@example.org adresine gitti", "Şifre /etc/app2/conf3 dosyasında", "dosyayı deşifre zebra2026! etti",
         "seed phrase: twelve words", "The seed phrase is a list of words that are made by the wallet and that nobody else may see at any time", "mnemonic: words that help people learn the names and dates which matter most", "The private key: see docs",
         "token: 12:34:56", "token: 10:30:15Z", "next_token: 48213377", "input_token: 128k/200k", "api_token: 2026-12-27", "secret: 2026-12-27T10:00:00Z", "secret: v11.88.1-rc", "token: /run/secrets/token2026", "secret: docs/keys-2.md", "secret: src/auth/v2", "token: https://example.org/a1?b=2", "secret: vault.example.org:8200", "token: user1@example.org",
         "token=$API_TOKEN_2", "DB_PASS=$ADMIN_PASS_2", "${DB_PASSWORD:-zebra7}", "${API_TOKEN:-zebra77z}", "token: ${{ secrets.API_TOKEN_2 }}", "token={{ api_token_2 }}", "token: {token_1}", 'token = f"{user_1}-abc"', "token=%API_TOKEN_2%", "token: $(cat token2.txt)", "api_key: !Ref ApiKey2", "token: !vault |", "token: *default_token_1", "token: process.env.API_TOKEN_2",
         "token = get_token(1)", "secret = os.environ['KEY_1']", 'token = os.environ["KEY_1"]', "token = self.client.read_v2(user_1, name='a b').strip()", "token: Map<string,int32>", "token: string|null", "token: <your-token-1>", "token: **required**", "token => fetch(token_1)", "spl_token::Token2022", '{"token":"","user":"zebra77"}', '{"password":null,"user":"zebra77"}',
         "password = hash_password(user_1, rounds=12)", "password={password_1}", "password = bcrypt.hash('zebra7')", "Password:</label><input name=\"p1\">", "?token=abc&user=zebra77"]
EXAMPLES = [f"Use {text} for it." for text in [*TOKENS, *SENTENCES, *(text for text, _ in SECRETS)]] + PLAIN


def _in_the_plugin(runtime: str) -> list[str]:
    script = (f"const {{ scrubSecrets }} = await import({json.dumps((ROOT / 'plugins/opencode/src/lib/scrubber.ts').as_uri())});"
              "let text = ''; for await (const part of process.stdin) text += part;"
              "console.log(JSON.stringify(JSON.parse(text).map((example) => scrubSecrets(example))))")
    r = subprocess.run([runtime, *(["--input-type=module"] if runtime == "node" else []), "-e", script], input=json.dumps(EXAMPLES), capture_output=True, text=True, timeout=110)
    if r.returncode and "ERR_UNKNOWN_FILE_EXTENSION" in r.stderr:
        pytest.skip("this node does not read TypeScript")
    assert r.returncode == 0, r.stderr[-500:]
    return json.loads(r.stdout)


def test_nothing_of_the_value_is_left():
    """A password with a symbol was cut there: the first part went, the rest stayed."""
    assert [text for text, value in SECRETS if value in scrub(text) or value[-5:] in scrub(text)] == []


def test_the_rules_need_no_time_for_a_long_text_without_blanks():
    start = time.monotonic()
    for text in ("password:", "token=", "token:", "a_secret_key-", "12345678:", "http://a:", "*", " ", "`", "'\"", "\\", "(", "a(", "a.", "a-", "a1", "token=a(", "token=a.b(", "token={", "x_pass=<", "curl ", "curl -u a:", "Basic ", "SG.", "MTIz", "zebra ", "1. zebra ",
                 "password is ", "password of ", "şifre ", "şifre a1", "seed phrase: ", "mnemonic zebra ", "private key ", ',"a":', "-", "-----BEGIN PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----\n", "-----BEGIN PRIVATE KEY-----" + "z7Z" * 30 + "\n", HEADER + " is it.\n" + " " * 79 + "\n" + " " * 40 + "MIIEvQIBADANBgkqhkiG9w0B" + "+" * 1000 + "<", "token: *a", "token: 0x"):
        scrub("db_password=" + text * (100_000 // len(text)))
        scrub(text * (100_000 // len(text)))
    assert time.monotonic() - start < 30


def test_no_short_text_keeps_the_rules_busy():
    """A line of code with a few signs and blanks in an open bracket took minutes, because each of them could be read in two ways."""
    def stop(*_):
        raise AssertionError("still busy")
    made, before = random.Random(1), signal.signal(signal.SIGALRM, stop)
    parts = ["a", "x_y", "0.5", "-", ",", "=", "|", ":", "*", "?", "&", "<", ">", ";", ".", " ", " ", " ", "\n", "(", ")", "[", "]", "{", "}", "()", "[1]", "{a}", "${", "'", '"', "'a'", "\\", "zebra "]
    signal.alarm(30)
    try:
        for text in ("token = values(" + "?, " * 40 + "?)::text", "token = tensor([" + "-0.1234, " * 60 + "-1])", "token = parse(" + "&arg, " * 40 + ")->next", "token = a" + "[x]" * 150 + "!x"):
            scrub(text)
        for _ in range(4000):
            scrub(made.choice(["token = ", "password: ", "DB_PASS=", "secret=f(", "token={", "pwd=a.b([", "The password is ", "curl -u a:", "seed phrase: ", HEADER, f"{HEADER}\n{ROWS[0]}\n", "token: *"])
                  + "".join(made.choice(parts) for _ in range(made.randrange(1, 7))) * made.choice([8, 60, 150]) + made.choice(["", ")", "]", "}", "!x"]))
    finally:
        signal.signal(signal.SIGALRM, before)
        signal.alarm(120)


def test_a_url_keeps_what_follows_the_key():
    assert scrub("https://example.org/?access_token=" + "z7" * 8 + "&user=zebra") == "https://example.org/?access_token=[REDACTED:generic]&user=zebra"
    assert scrub('{"token":"' + "z7" * 8 + '","user":"zebra"}') == '{"token":"[REDACTED:generic]","user":"zebra"}'


@pytest.mark.parametrize("runtime", ["bun", "node"])
def test_both_scrubbers_hide_the_same(runtime):
    if shutil.which(runtime) is None:
        pytest.skip(f"no {runtime}")
    python = [scrub(example) for example in EXAMPLES]
    assert [example for example, text in zip(EXAMPLES, python) if (text == example) != (example in PLAIN)] == []
    assert [pair for pair in zip(python, _in_the_plugin(runtime)) if pair[0] != pair[1]] == []


@pytest.mark.parametrize("runtime", ["bun", "node"])
def test_a_long_value_is_hidden_and_so_is_the_key_behind_it(runtime, monkeypatch):
    """Bun gave a rule up without a word when a value had more than about 16,000 characters, and then all behind it stayed too."""
    if shutil.which(runtime) is None:
        pytest.skip(f"no {runtime}")
    forms = ("secret={}", 'client_secret: "{}"', "token: {}", "DB_PASS={}", "password={}", '"password":"{}"', "The password is {}", "curl " + "-u zebra:{} https://example.org")
    values = {unit: [("X7zebra9" + unit * (size // len(unit) + 1))[:size] for size in sizes] for units, sizes in (
        (("Zk3x9Qw7", "x!7#z$9%", "a/B3+xZ9"), (17_000, 30_000, 100_000)), (("a,", ",", "a7,", "a'", "a{"), (9_000, 16_000))) for unit in units}
    behind = "Hn5r8Tv2Wd6q"
    texts = [(unit, f"{form.format(value)}\nclient_secret={behind}\n") for form in forms for unit, all_sizes in values.items() for value in all_sizes]
    monkeypatch.setattr(sys.modules[__name__], "EXAMPLES", [text for _, text in texts])
    for (unit, text), python, plugin in zip(texts, [scrub(text) for _, text in texts], _in_the_plugin(runtime)):
        assert ("X7zebra9" in plugin, behind in plugin, plugin == python) == (False, False, True), (text[:20], unit, len(text))
