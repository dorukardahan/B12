"""Unit tests for b12_pii_scrubber.scrub.

Run via:  python3 -m pytest scripts/tests/test_b12_pii_scrubber.py -v
"""
import base64
import hashlib
import os
import signal
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from b12_pii_scrubber import scrub


def test_anthropic_sk_ant_redacted():
    src = "key is sk-ant-api03-Abc123XYZdef456ghi789jklmnoPQRSTUVWXYZ-abcdefg_HIJKLMNOP"
    out = scrub(src)
    assert "[REDACTED:anthropic]" in out
    assert "sk-ant-api03" not in out


def test_openai_project_key_redacted():
    src = "OPENAI_API_KEY=sk-proj-AbcDefGhi123456jklMnoPQRSTUVwxyz789abcDEFGHIJ"
    out = scrub(src)
    assert "[REDACTED:openai_project]" in out
    assert "sk-proj-AbcDefGhi123456jklMnoPQRSTUVwxyz789abcDEFGHIJ" not in out


def test_github_pat_redacted():
    src = "use ghp_AbcDefGhiJklMnoPqrStUvWxYz0123456789 for CI"
    out = scrub(src)
    assert "[REDACTED:github_pat]" in out
    assert "ghp_" not in out


def test_slack_bot_token_redacted():
    src = "SLACK_BOT_TOKEN=xoxb-1234567890-9876543210-AbcDefGhiJklMnoPqrSt"
    out = scrub(src)
    assert "[REDACTED:slack_bot]" in out
    assert "xoxb-1234567890-9876543210-AbcDefGhiJklMnoPqrSt" not in out


def test_aws_access_key_redacted():
    src = "AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE"
    out = scrub(src)
    assert "[REDACTED:aws_access]" in out
    assert "AKIA" not in out


def test_aws_secret_key_redacted():
    src = 'aws_secret_access_key = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"'
    out = scrub(src)
    assert "[REDACTED:aws_secret]" in out
    assert "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY" not in out


def test_bearer_token_redacted():
    src = 'curl -H "Authorization: Bearer abc123def456ghi789jklmnopqr"'
    out = scrub(src)
    assert "[REDACTED:bearer]" in out
    assert "abc123def456ghi789jklmnopqr" not in out


def test_jwt_redacted():
    src = "session token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c after login"
    out = scrub(src)
    assert "[REDACTED:jwt]" in out
    assert "eyJhbGciOiJIUzI1NiJ9" not in out


def test_generic_api_key_pattern_redacted():
    src = "api_key=plaintext_secret_value_here_long_enough"
    out = scrub(src)
    assert "[REDACTED:generic]" in out
    assert "plaintext_secret_value_here_long_enough" not in out


def test_true_negative_env_var_reference():
    # Mentioning OPENAI_API_KEY without a value should NOT be redacted.
    src = "set OPENAI_API_KEY in your env file before running"
    out = scrub(src)
    assert out == src, f"unchanged content was modified: {out!r}"


def test_google_api_key_redacted():
    # Real Google API keys are "AIza" + 35 chars = 39 total.
    src = "GOOGLE_API_KEY=AIza" + "SyD0123456789abcdefghijklmnopqrstuv" + " end"
    out = scrub(src)
    assert "[REDACTED:google_api]" in out
    assert "AIzaSyD0123456789" not in out


def test_stripe_secret_key_redacted():
    # Build the fixture by concatenation so no contiguous key literal lands in
    # source (avoids tripping GitHub secret-scanning push protection); the
    # regex still matches the runtime-joined value.
    key = "sk_" + "live_" + "51AbcDefGhiJklMnoPqrStUv0123"
    src = f"STRIPE_KEY={key} done"
    out = scrub(src)
    assert "[REDACTED:stripe]" in out
    assert key not in out


def test_pem_private_key_block_redacted():
    src = (
        "before\n-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEA1234567890abcdef\nlinetwo\n"
        "-----END RSA PRIVATE KEY-----\nafter"
    )
    out = scrub(src)
    assert "[REDACTED:pem_private_key]" in out
    assert "MIIEowIBAAKCAQEA" not in out
    # surrounding non-secret text preserved
    assert "before" in out and "after" in out


def test_pem_encrypted_pkcs8_block_redacted():
    # PKCS#8 encrypted keys (ssh-keygen -m PKCS8 / OpenSSL) use "ENCRYPTED".
    src = (
        "x\n-----BEGIN ENCRYPTED PRIVATE KEY-----\n"
        "MIIFHzBJBgkq1234567890abcdef\nbody\n"
        "-----END ENCRYPTED PRIVATE KEY-----\ny"
    )
    out = scrub(src)
    assert "[REDACTED:pem_private_key]" in out
    assert "MIIFHzBJBgkq" not in out


def test_pem_pgp_private_key_block_redacted():
    # GPG armored secret-key export: "PGP PRIVATE KEY BLOCK".
    src = (
        "x\n-----BEGIN PGP PRIVATE KEY BLOCK-----\n"
        "lQVYBGabcdef1234567890\nbody\n"
        "-----END PGP PRIVATE KEY BLOCK-----\ny"
    )
    out = scrub(src)
    assert "[REDACTED:pem_private_key]" in out
    assert "lQVYBGabcdef" not in out


# Put together here, so that no scanner takes the tests for a leak
HEADER = "-----BEGIN " + "PRIVATE KEY-----"
HIDDEN = "[REDACTED:pem_private_key]"
MADE_UP = b"\x30\x82\x04\xbd\x02\x01\x00\x30\x0d\x06\x09" + b" an invented key that opens no door, and nobody has ever used it for anything at all.." * 3
ROWS = [base64.b64encode(MADE_UP).decode()[n:n + 64] for n in range(0, 256, 64)]
LAST = "Qx7mPw=="


@pytest.mark.parametrize("behind", [
    " has to be the first line.", " satırı yoksa dosya okunmaz.", ", and the reader stops there.", "\nThis file was empty.", "\n\nThen we read the next file, and it was fine.",
    "`, then the rows.\n- Decision: we refuse such a file.\n\n## Key Learnings\n- The reader stops at an empty line.\n\n## Files modified\n- src/reader2.py\n",
    '", "next": "The reader stops there.", "count": 3}', "\\nThis file was empty.\\n\\n## Files\\n- src/reader2.py", "\n> The reader stops there.\n| a | b |\n| 1 | 2 |", "\n\nReader\n\nIt stops there.",
    ' "KeyReaderV2Test" fails.', "\nsrc/main/java/org/example/KeyReader2IntegrationTest\nThen on.", "\nfeature/keyReader2\nThen on.", "\n20261227\nThen on.", "\nVersion: the reader is at 2.\nComment: we keep it.", "\n" + "0a1b2c3d4e" * 4 + "\nThen on.",
])
def test_a_sentence_behind_the_header_of_a_key_stays(behind):
    """A bare header took everything up to the end of the text with it."""
    assert scrub(f"The file begins with {HEADER}{behind}") == f"The file begins with {HIDDEN}{behind}"


@pytest.mark.parametrize("learned", [
    "The contract 0x" + "a1B2c3D4e5" * 4 + " is live", "Fixed in https://github.com/Zebra-Org/Reader2/commit/" + "0a1b2c3d4e" * 4, "See https://docs.example.org/document/d/1" + "aBcDeFgH7j" * 4 + "x/edit",
    "The host key is SHA256:" + "aB3dE7hJkL9" * 3 + "+/zebra7zE", "The deploy key is ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "aB3dE/hJ9L+" * 4 + " deploy", "The public key is MCowBQYDK2VwAyEA" + "aB3dE/hJ9L+" * 4 + "=",
    "KeyReaderV2IntegrationTest and scrubPrivateKeyBlockFast call it", "src/main/java/org/example/AuthenticationController2IntegrationTest.java is new", '"integrity": "sha512-' + "aB3dE/7hJ+" * 8 + 'zebra=="',
])
def test_what_looks_like_a_key_in_a_summary_does_not_cost_its_sections(learned):
    summary = f"# Session summary\n\n## Decisions\n- We refuse a file without {{}}.\n- The reader stops at an empty line.\n\n## Key Learnings\n- {learned}\n- It read past the last line.\n\n## Files modified\n- src/reader2.py\n"
    assert scrub(summary.format(HEADER)) == summary.format(HIDDEN)


@pytest.mark.parametrize("form", ["\n{}", "\r\n{}", "\\n{}", "\\\\n{}", "\\r\\n{}", "\n    {}", "\n> {}", "\n| {}", "\n+{}", "\n-{}", "\n- {}", '\\n" +\n  "{}', '",\n  "{}', '", "{}', "\n    12\t{}", "\n12:{}", " {}", "|{}", "%0A{}", "<br>{}",
                                  "\n2026-12-27T10:00:00Z app[7]: {}", "$\n{}", "'\necho '{}", '</span>\n<span class="line">{}', "\nold.pem:2:{}", "\n# {}", '\\n","stream":"out"}}\n{{"pod":"' + "reader-of-zebras " * 18 + '","log":"{}'])
@pytest.mark.parametrize("behind", ["", "\nThen we read the next file.", '"}', "...", " [truncated]", "\n-----END PRIV"])
def test_a_key_that_was_cut_off_is_covered_to_its_last_line(form, behind):
    for before in ("", "\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,0A1B2C3D4E5F6071\n", " (the old one)", "\n# do not use this one", "\nIt is the key of the old reader. " * 12):
        for rows in ([*ROWS, LAST], [ROWS[0], ROWS[1][:30]], [ROWS[0][:40]]):
            text = scrub(f"Look: {HEADER}{before}{''.join(form.format(row) for row in rows)}{behind}")
            assert HIDDEN in text and [row for row in rows if row[:6] in text or row[-6:] in text] == [], text
            assert behind.strip(" \n") in text


@pytest.mark.parametrize("row", ["aB3dE7hJkL9nPq2sTuV4xYzA6abcd/7hJkL9nPq2sTuV4xYzA6bCdE7fGhI9jKlM", "zebra/+nohJKtigerWQlionPlkmonkeyRTzebuGHotterVBNbearXCVwolfJKLfoxQ"])
def test_a_key_with_a_password_can_begin_with_any_sign(row):
    """In the older form its rows are encrypted, and only the line before them is always the same."""
    for before in ("Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,0A1B2C3D4E5F6071\n\n", "DEK-Info: DES-EDE3-CBC,0A1B2C3D4E5F6071\n\n" + "2026-12-27 app: "):
        assert scrub(f"{HEADER}\n{before}{row}\n{row[:21]}") == HIDDEN


def test_a_row_with_small_letters_before_a_slash_is_no_path():
    row = "aB3dE7hJkL9nPq2sTuV4xYzA6abcd/7hJkL9nPq2sTuV4xYzA6bCdE7fGhI9jKlM"
    assert scrub(f"{HEADER}\n{row}\n{row[:21]}\nThen on.") == f"{HIDDEN}\nThen on."


@pytest.mark.parametrize("sign, written", [("+", "\\u002B"), ("+", "%2B"), ("/", "\\/"), ("/", "%2F")])
def test_a_sign_of_a_cut_key_can_be_written_out(sign, written):
    row = f"aB3dE{sign}7hJkL9{sign}nPq2sTuV{sign}4xYzA6" * 2
    text = scrub(f"key={HEADER}\\n{ROWS[0]}\\n{row}\\n{row[:33]}".replace(sign, written))
    assert text == f"key={HIDDEN}"


@pytest.mark.parametrize("start", ["MC4CAQAwBQYDK2Vw", "MHcCAQEEI", "MIGHAgEAMBMG", "MIHsMFcGCSqG", "MIIFHzBJBgkq", "b3BlbnNzaC1r", "lQOYBGabcd", "lFgEZabcd", "xVgEZabcd", "xcLYBGabcd"])
def test_a_key_is_known_by_its_first_signs_wherever_it_begins(start):
    text = f"{HEADER}\n" + "This is the key of the old reader, and nobody uses it now. " * 9 + f"\nKEY_1={start}EFGH\nKEY_2=aB3dE7hJkL9n\nThen on."
    assert scrub(text) == f"{HIDDEN}\nThen on."


@pytest.mark.parametrize("between", [
    "\n{}", '\n{{"level":"info","ctx":"' + "the reader waits " * 90 + '","msg":"{}"}}', "\nthe reader calls scrubPrivateKeyBlock2 and waits\n" * 25 + "{}", "\n" + '      "integrity": "sha512-' + "aB3dE/7hJ+" * 8 + 'zebra=="\n' * 9 + "{}",
], ids=["rows", "log", "code", "lockfile"])
def test_the_length_of_a_text_does_not_matter(between):
    """Rows can lie far apart, and in the plugin one rule for all of it was given up in a text of 125,000 characters."""
    text = f"{HEADER}\n{ROWS[0]}" + "".join(between.format(row) for row in ROWS[1:] * (250_000 // 3 // len(between.format(ROWS[1])))) + "\nThen on."
    start = time.monotonic()
    assert scrub(text).startswith(HIDDEN) and scrub(text).endswith("Then on.") and [row for row in ROWS if row in scrub(text)] == []
    assert time.monotonic() - start < 20


@pytest.fixture
def at_most_five_seconds():
    """A rule that is kept busy would never come back."""
    def stop(*_):
        raise AssertionError("still busy")
    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(5)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, before)


SUMS = {kind: [hashlib.new(kind, f"zebra {n}".encode()).hexdigest().upper() for n in range(400)] for kind in ("sha256", "sha1")}


@pytest.mark.parametrize("tokens", [["Zebra" + "7" * 40 + "x"], ["AB" + "1234567890" * 4 + "cd"], SUMS["sha256"], SUMS["sha1"], ["ZB" + "0" * 40 + "zb"], ["ZebraBackup202612280120001234567894711Z.tar"],
                                    ["Zebra" + "7" * 2000 + "x"]],
                         ids=["digits in a word", "digits between letters", "SHA-256", "SHA-1", "zeros", "time stamp", "2,000 digits"])
def test_a_token_with_many_digits_does_not_keep_the_scrubber_busy(tokens, at_most_five_seconds):
    """Behind the header a row of digits could be cut into parts in very many ways, and each was tried."""
    for token in tokens:
        for text in (f"{HEADER}\n{token}", f"The file begins with {HEADER}, and the check gave {token} for it.", f"{HEADER}\n{ROWS[0]}\n{token}\n", f"- We refuse {HEADER}.\n- The name is {token}."):
            assert HIDDEN in scrub(text)


def test_a_name_in_capitals_with_a_number_stays():
    for line in ("B12", "PR281", "ZB7000 and more", "KeyReaderV2Test"):
        assert scrub(f"The reader wants {HEADER}\n{line}\nThen on.") == f"The reader wants {HIDDEN}\n{line}\nThen on."


@pytest.mark.parametrize("size, gap", [(4, " "), (5, "-"), (8, " "), (6, " | ")])
def test_a_key_in_groups_is_covered(size, gap):
    whole = "".join(ROWS)
    text = scrub(f"{HEADER}\n" + gap.join(whole[n:n + size] for n in range(0, len(whole), size)) + "\nThen we read on.")
    assert text.startswith(HIDDEN) and len(text) < len(HIDDEN) + 30


def test_a_whole_key_goes_with_all_that_stands_in_it():
    text = f"a {HEADER}\nsome words\n\n{ROWS[0]}\n(a note)\nz\n{HEADER.replace('BEGIN', 'END')} b {HEADER} c"
    assert scrub(text) == f"a {HIDDEN} b {HIDDEN} c"


ACCOUNT = "0x" + "a1B2c3D4e5" * 4


@pytest.mark.parametrize("form", ["Token: {}", "token={}", "**Token:** `{}`", "Token: *{}*", '{{"token": "{}", "n": 1}}', "The token: {}, on two chains.", "Token: [{}](https://example.org/a)", "https://example.org/?token={}&chain=1", "my_token = '{}'"])
def test_the_address_of_a_contract_is_no_key(form):
    """A key of a wallet has 64 hex characters, an address has 40."""
    assert scrub(form.format(ACCOUNT)) == form.format(ACCOUNT)
    for value in (ACCOUNT + "...", ACCOUNT + "\n    " + "a1B2c3D4" * 3):   # the key of a wallet, cut off or wrapped there
        assert ACCOUNT not in scrub(f"Token: {value}")
    for value in (ACCOUNT[:-1], ACCOUNT + "f", "0x" + "a1B2c3D4" * 8, ACCOUNT[2:], ACCOUNT + "-" + "z7" * 8, ACCOUNT + "." + "z7" * 8):
        assert value not in scrub(form.format(value)) and value[-12:] not in scrub(form.format(value))


@pytest.mark.parametrize("name", ["Secret", "client_secret", "API key", "api-key", "apiKey", "private_key", "Private key", "ZEBRA_SECRET_KEY", "secret_token", "ZEBRA_SECRET_ACCESS_TOKEN", "clientSecretToken", "token_secret",
                                  "The secret token", "privateKeyToken", "gizli anahtar", "Private Key Token", "Secret access token", "secret.token", "API key for the token"])
def test_an_address_after_the_name_of_a_secret_is_covered(name):
    """No public address stands there, but the first 40 characters of a wallet key that was wrapped can."""
    rest = "a1B2c3D4" * 3
    for form in ("{}: {}", "{}={}", "**{}:** `{}`", '"{}": "{}"', "{}: [{}](https://example.org/a)", "> 1 | {}: {}\n> 2 | " + rest, "{}: {}\\n" + rest):
        assert ACCOUNT not in scrub(form.format(name, ACCOUNT)), form


@pytest.mark.parametrize("name", ["Token", "The token", "ZEBRA_TOKEN", "token_address", "Token contract", "contract", "address", "No secret, but the token", "privateSaleToken"])
def test_an_address_after_the_name_of_a_token_stays(name):
    for form in ("{}: {}", "{}: `{}`, on two chains", '"{}": "{}"'):
        assert scrub(form.format(name, ACCOUNT)) == form.format(name, ACCOUNT)


@pytest.mark.parametrize("line", ["secret_token=settings.webhook_secret", "private_token=self.private_token", "reader.open(url, secret_token=config.reader_secret)", "secret_token: configuration", "apiKeyToken: authentication", "client_secret=settings.client_secret"])
def test_a_line_of_code_with_such_a_name_stays(line):
    assert scrub(line) == line


@pytest.mark.parametrize("name", ["Token", "Secret", "API key", "private_key", "client_secret", "gizli anahtar"])
def test_the_key_of_a_wallet_is_covered(name):
    assert "a1B2" not in scrub(f"{name}: 0x" + "a1B2c3D4" * 8)


@pytest.mark.parametrize("name", ["Token", "Secret", "API key", "ACCESS_TOKEN", "gizli anahtar"])
@pytest.mark.parametrize("key", ["zebra77zebra77", "Zebra_77_zebra_77", "zebrazebra77"])
def test_a_key_in_italics_is_no_alias(name, key):
    for form in ("{}: *{}*", "{}: *{}*, and so on", "{}: *{}.*", "- {}:  *{}*\n"):
        assert key not in scrub(form.format(name, key))
    for alias in (f"{name}: *{key}", f"{name}: *{key}\nnext: 1", f"{{a: 1, {name}: *{key}}}"):
        assert scrub(alias) == alias


def test_db_uri_with_credentials_redacted():
    src = "DATABASE_URL=postgres://admin:s3cretPassw0rd@db.internal:5432/app"
    out = scrub(src)
    assert "[REDACTED:db_uri]" in out
    assert "s3cretPassw0rd" not in out


def test_db_uri_without_credentials_not_redacted():
    # No user:pass@ segment → must NOT be redacted.
    src = "connect to postgres://localhost:5432/app for local dev"
    out = scrub(src)
    assert out == src, f"credential-free URI was modified: {out!r}"


def test_turkish_credential_keywords_redacted():
    for src in (
        "parola=cokGizliParola123",
        "şifre: superSecretValue99",
        "gizli anahtar = abcdef1234567890",
    ):
        out = scrub(src)
        assert "[REDACTED:generic]" in out, f"not redacted: {src!r} -> {out!r}"


def test_credentials_in_markdown_and_json_redacted():
    # An agent writes them like this in a reply.
    for src in (
        "Password: `Sesame77Open99xx`",
        "**Password:** Sesame77Open99xx",
        "`password`: `Sesame77Open99xx`",
        "**Şifre**: Sesame77Open99xx",
        '{"password": "Sesame77Open99xx"}',
    ):
        out = scrub(src)
        assert "Sesame" not in out and "[REDACTED:generic]" in out, f"not redacted: {src!r} -> {out!r}"
    for src in ("The `password` field: see `docs`.", "**Token** counts: 12 of 40.", "The secret is out: it works."):
        assert scrub(src) == src


def test_version_string_not_redacted():
    # A dotted version number must not trip the generic/secret patterns.
    src = "upgraded to version=1.2.3 and host localhost:5432/app"
    out = scrub(src)
    assert out == src, f"benign string was modified: {out!r}"


def test_disable_env_var_skips_scrub():
    src = "OPENAI_API_KEY=sk-proj-AbcDefGhi123456jklMnoPQRSTUVwxyz789abcDEFGHIJ"
    previous = os.environ.get("B12_DISABLE_PII_SCRUB")
    os.environ["B12_DISABLE_PII_SCRUB"] = "1"
    try:
        out = scrub(src)
        assert out == src
    finally:
        if previous is None:
            os.environ.pop("B12_DISABLE_PII_SCRUB", None)
        else:
            os.environ["B12_DISABLE_PII_SCRUB"] = previous


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
