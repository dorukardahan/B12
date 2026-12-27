"""B12 PII / secret scrubber.

Memory ingestion is a great honeypot: a user pastes `OPENAI_API_KEY=sk-...`
into Claude Code, B12 captures the line as a "decision" and surfaces it on
every future search. This module runs a fast regex sweep on every write
and replaces matches with `[REDACTED:<type>]` BEFORE the row hits SQLite.

Conservative by design — false positives are preferable to leaks. The
sweep is gated by `B12_DISABLE_PII_SCRUB=1` for users who explicitly
want raw capture (debugging the daemon, etc).

Public API:
    scrub(content: str) -> str
    scrub_all(value) -> value     every text in a list or a dict
    b12_pii_scrubber.py < text    for the hooks (b12_scrub in hooks/_b12_common.sh)
"""
import os
import re

# The parts of the rules for a value after a name. scrubber.ts holds the same text, so JavaScript decides what may stand
# here: \x60 is the backtick, and `ıİ` stands beside `a-z` because JavaScript folds neither of them. Every repetition is
# bounded, or is the last part of its rule, so that a long row of the same character costs no time.
_QUOTE = r"[\x60'\"]"
# What follows a quote that closes the value. Any other quote belongs to the value.
_CLOSED = (r"(?:[\x60'\"*,;:.)}\]>]{0,6}(?:\s|$)|[,;:)}\]>]{1,4}\\{0,3}[\x60'\"{\[<]|/?>|\)[.;,)\]]"
           r"|[,;&]\s?[a-zıİ_]{2,30}[=:]|\\[nrt])")
# What follows a word that is the whole value.
_STOP = rf"(?=[;,.:)}}\]>*]{{0,6}}(?:\s|$|\\[nrt]|\\{{0,3}}{_QUOTE}{_CLOSED}))"
# The next name in JSON without blanks: {"password":null,"port":5432}.
_NEXT = r"\\{0,3}[\x60'\"][a-z0-9ıİ_.$ \-]{1,40}\\{0,3}[\x60'\"]\s{0,3}:"
# One character of a password, and one of a key: that one also ends before ", " and before ",user=".
_CHAR = rf"(?:[^\s\x60'\",{{]|[,{{](?!{_NEXT})|{_QUOTE}(?!{_CLOSED}))"
_KEY_CHAR = (rf"(?:[^\s\x60'\"\\,;{{]|[,;](?!\s|$|{_NEXT}|[a-zıİ_][a-z0-9ıİ_]{{1,30}}[=:])|{{(?!{_NEXT})"
             rf"|\\(?!\\{{0,3}}{_QUOTE}{_CLOSED})|{_QUOTE}(?!{_CLOSED}))")
# The rest of a value. One step takes some special signs and the whole row of ordinary ones behind them: Bun counts the steps of
# a group, and gives a rule up without a word when there are more than about 16,000. Then a long value and the keys behind it would
# stay readable in the plugin. Nothing may follow these parts in a rule, since a row could be read in many ways.
_REST = rf"[^\s\x60'\",{{]*(?:(?:[,{{]+(?!{_NEXT})|{_QUOTE}+(?!{_CLOSED}))[^\s\x60'\",{{]*)*"
_KEY_REST = (rf"[^\s\x60'\"\\,;{{]*(?:(?:[,;]+(?!\s|$|{_NEXT}|[a-zıİ_][a-z0-9ıİ_]{{1,30}}[=:])|{{+(?!{_NEXT})"
             rf"|\\+(?!\\{{0,3}}{_QUOTE}{_CLOSED})|{_QUOTE}+(?!{_CLOSED}))[^\s\x60'\"\\,;{{]*)*")
# Between the name and the value. Markdown and JSON put quotes, backticks or asterisks around the colon. ${NAME:-value} is a variable.
_IS = r"[\x60*'\"]{0,9}\s{0,40}(?:=|:(?![\-=?+][^\s{}\x60'\"]{0,80}\}))[\s\x60'\"]{0,40}(?:\*{1,3}[\s\x60'\"]{1,20}){0,4}(?![\s\x60'\"]|\*{1,3}[\s\x60'\"])"
# The same for the two older rules, without a YAML alias. A word that an asterisk closes too is in italics, and no alias.
_IS_LONG = r"[\s\x60*'\"]{0,40}"
_ALIAS = rf"[ \t]{{1,9}}\*[a-zıİ_][a-z0-9ıİ_]{{0,60}}(?![;,.:)}}\]>]{{0,5}}\*){_STOP}"
# get_token(1), os.environ["KEY_1"], Map<string,int>: a name and a pair of brackets, with nothing glued to its end. Each
# character can be read in one way only, or a line that does not fit in the end would take minutes: brackets come in pairs,
# and of the two forms for a blank never both match.
_ARGUMENT = (r"(?:\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[^\s()\[\]'\"]"
             r"|(?<=[,=+|:*/?&%<>\-])\s{1,30}(?!\s)|(?<![,=+|:*/?&%<>\-\s])\s(?=[=+|*/?&%<>:\-]))")
_ARGUMENTS = rf"(?:{_ARGUMENT}|\({_ARGUMENT}{{0,80}}\)|\[{_ARGUMENT}{{0,80}}\]){{0,200}}"
_BRACKETS = rf"(?:\({_ARGUMENTS}\)|\[{_ARGUMENTS}\]|<(?:[a-z0-9ıİ_.,|?\[\] ]|<[a-z0-9ıİ_.,|?\[\] ]{{0,60}}>){{0,60}}>)"
_NAME = r"[a-zıİ_]{1,40}(?:[0-9]{1,3}[a-zıİ_]{1,40}){0,2}[0-9]{0,3}"
_CALL = rf"{_NAME}(?:\.{_NAME}){{0,5}}{_BRACKETS}(?:\.{_NAME}|{_BRACKETS}){{0,5}}{_STOP}"
# self.get_token(x), hash_password(x): the longer rules skip a call only when its name has more than one part.
_PARTS = r"_{0,2}[a-zıİ]{2,30}[0-9]{0,3}(?:[._]{1,2}[a-zıİ]{1,30}(?:[0-9]{1,3}[a-zıİ]{1,30})?[0-9]{0,3}){1,6}"
_LONG_CALL = rf"{_PARTS}(?:{_BRACKETS}(?:\.{_NAME}|{_BRACKETS}){{0,5}}{_STOP}|[(\[]\s{{0,3}}(?:[\r\n]|$))"
# <your password>, ${NAME}, {{ name }}, {name}, f"{name}", $(command), %(name)s, and what was hidden already.
_IN_BRACES = r"(?:\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[^\s{}'\"]|(?<=[,=+|:?{])\s{1,30}(?!\s)|(?<![,=+|:?{\s])\s(?=[|=+?:}]))"
_PLACEHOLDER = (rf"\[REDACTED:|r?fr?['\"][^\n'\"]{{0,80}}\{{[a-zıİ_]|<[^<>\n\x60'\"]{{1,80}}>{_STOP}|</[a-zıİ]|\$\(\s?[a-z0-9ıİ_./\-]{{1,60}}[\s)]|\$\{{{{1,2}}\s?[a-zıİ_]|%\([a-zıİ_][a-z0-9ıİ_]{{0,60}}\)s"
                rf"|[$#%@]?\{{(?:{_IN_BRACES}|\{{{_IN_BRACES}{{0,60}}\}}){{0,60}}\}}{_STOP}")
_DATE = (rf"[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}(?:[t_ ][0-9]{{2}}:?[0-9]{{2}}(?::?[0-9]{{2}})?(?:\.[0-9]{{1,9}})?(?:z|[+\-][0-9]{{2}}:?[0-9]{{2}})?)?{_STOP}|[0-9]{{1,2}}:[0-9]{{2}}(?::[0-9]{{2}})?(?:z|am|pm)?{_STOP}")
_UNIT = r"(?:[kmgbtxshd%$€£₺]|[kmg]i?b|ms|sec|min|px)?"
# 128k, 12/12, $2.50/1M, 15$/MTok, 230ms(p50)
_COUNT = (rf"[~+\-]?[$€£₺]?[0-9][0-9.,_]{{0,20}}{_UNIT}(?:[/:+\-][$€£₺]?[0-9][0-9.,_]{{0,20}}{_UNIT}){{0,3}}(?:/[a-zıİ]{{1,6}}[0-9]{{0,3}}|\([a-z0-9ıİ]{{1,6}}\))?{_STOP}"
          rf"|v?[0-9]{{1,4}}(?:\.[0-9x]{{1,4}}){{1,3}}(?:[.+\-]?[a-zıİ]{{1,6}}[.\-]?[0-9]{{0,3}})?{_STOP}")
_HOST = r"(?:[a-zıİ]{1,25}[0-9]{0,3}(?:-[a-z0-9ıİ]{1,15}){0,4}\.){1,5}(?:com|org|net|io|dev|ai|app|co|cloud|edu|gov|local|internal|test|example|tr|de|uk)"
_ADDRESS = (rf"[a-zıİ][a-z0-9ıİ+.\-]{{1,20}}://|(?:[a-z0-9ıİ._+\-]{{1,64}}@)?{_HOST}(?::[0-9]{{1,5}})?(?:/[^\s\x60'\"]{{0,200}})?{_STOP}|localhost[:/]")
_FOLDERS = r"\.?[a-zıİ]{1,30}[0-9]{0,5}(?:[._\-/]{1,2}[a-zıİ]{1,30}[0-9]{0,5}|[._\-/][0-9]{1,5}){0,12}"
_PATH = (r"[a-zıİ]:[\\/]|/(?:etc|home|users|usr|var|run|tmp|opt|srv|mnt|app|data|dev|private|library|volumes|root|workspace|keys|secrets|config|api)/"
         rf"|(?:~|\.{{1,2}})/{_FOLDERS}/?(?::[0-9]{{1,6}})?{_STOP}"
         rf"|id_(?:rsa|dsa|ecdsa|ed25519)(?:_[a-z0-9ıİ_]{{1,30}})?{_STOP}"
         rf"|/?{_FOLDERS}\.(?:json|ya?ml|toml|ini|conf|cfg|env|pem|key|crt|pub|p12|txt|md|csv|log|html?|py|sh|js|ts|tsx|go|rs|rb|java)(?::[0-9]{{1,6}})?{_STOP}")
_ELSEWHERE = r"(?:process|import\.meta)\.env\b|os\.environ\b"
# some-word-2, src/auth/v2, settings.key_1: words with a short number. As short as this no key can be told from them.
_WORDS = rf"/?[a-zıİ]{{2,30}}[0-9]{{0,2}}(?:[._\-/][a-zıİ]{{1,30}}[0-9]{{0,2}}|[._\-/][0-9]{{1,2}}[a-zıİ]?){{1,8}}/?{_STOP}"
# The public address of a contract or an account on a chain, also as a link in Markdown. A private key has 64 hex characters,
# and one that was cut or wrapped after 40 is no address. It stays readable after the name of a token only: no public address
# stands after a name that holds "secret", "private key" or "API key", and there it can be the first part of a key.
_ACCOUNT = rf"\[?0x[0-9a-f]{{40}}(?!\.\.|…|\s{{1,40}}[0-9a-f]{{24}}(?![0-9a-z]))(?:{_STOP}|(?=\]\(|&[a-zıİ_]{{1,30}}=))"
_A_TOKEN = rf"token(?!(?:[_\-][a-z0-9ıİ_\-]{{1,30}})?[\x60*'\"]{{0,9}}\s{{0,40}}[=:]{_IS_LONG}{_ACCOUNT})"
_TOKEN = (r"(?:(?:secret|pr[iıİ]vate[_\- ]?key|ap[iıİ][_\- ]?key)s?[a-z0-9ıİ_.\-]{0,30}(?: {1,2}[a-z0-9ıİ_.\-]{1,20}){0,2} {0,2}"
          rf"token|{_A_TOKEN})")
# A key of 12 characters or more keeps the rules it had, except for what is certainly none.
_NO_LONG_KEY = rf"{_DATE}|{_ADDRESS}|{_PATH}|{_ELSEWHERE}|{_LONG_CALL}"
_NO_KEY = (rf"{_PLACEHOLDER}|{_CALL}|{_NO_LONG_KEY}|{_COUNT}|{_WORDS}|[$&][a-zıİ_][a-z0-9ıİ_]{{0,60}}{_STOP}|%[a-zıİ_][a-z0-9ıİ_]{{0,60}}%{_STOP}"
           rf"|![a-zıİ_]{{2,30}}(?:\s|$)|[a-zıİ_.]{{1,40}}\)[.,;:)]|[a-z0-9ıİ_.~%+\-]{{0,7}}&[a-zıİ_]{{2,30}}=")
# In an address and in a list a plain value ends before the next name.
_NEXT_NAME = r"[&;,][a-zıİ_][a-z0-9ıİ_]{1,30}[=:]|\\[nrt]"
_NO_PASSWORD = (r"https?://|(?:[$&]|\*(?![^\s*]{1,80}\*))[a-zıİ_]{1,60}(?=[;,.]{0,3}(?:[\s\x60'\"]|$))"
                r"|!(?:secret|vault|env|env_var|ref|sub|include|reference)\s"
                rf"|\*{{0,3}}(?:{_PLACEHOLDER}|{_CALL})")
# Ab(cd: a bracket between two letters counts like a symbol.
_BRACKET = r"(?<=[a-zıİ])[(){}<>\[\]]{1,3}[a-zıİ]"
# Letters and signs that prove nothing are passed in one step: this is what keeps a long row of names fast. Where three more
# names of the rule follow soon, as in "pwd=pwd=pwd=pwd=", each would read thousands of characters. There only a few steps count.
_PLAIN = r"[^\s\x60'\"\\0-9!@#$%^&*+~?(){}<>\[\],;]"
_PASSWORD_ROW = r"(?:\S{0,100}?(?:pass(?:word|wd|phrase)?|pwd|parola|[şs][iıİ]fre)[a-zçğıİöşü]{0,3}[\x60*'\"]{0,9}[=:]){3}"
_KEY_ROW = r"(?:\S{0,100}?(?:key|secret|token|anahtar)[\x60*'\"]{0,9}[=:]){3}"
_SHOWS = rf"(?:[0-9]|[!@#$%^&*+~?](?:[^\s\x60'\"]|{_CHAR})|{_BRACKET})"
_STEP = rf"(?:{_PLAIN}{{1,200}}(?!{_PLAIN})|(?!{_PLAIN}){_CHAR})"
_A_PASSWORD = rf"(?=(?:{_PLAIN}{{1,60}}(?!{_PLAIN})|(?!{_PLAIN}){_CHAR}){{0,16}}?{_SHOWS}|(?!{_PASSWORD_ROW}){_STEP}{{0,40}}?{_SHOWS})({_CHAR}{{6}}{_REST}|[^\s\x60'\"]{{6,}})"
_KEY_SHOWS = rf"(?:[0-9]|[!@#$%^&*+~?][a-z0-9ıİ]|{_BRACKET})"
_KEY_STEP = rf"(?:{_PLAIN}{{1,60}}(?!{_PLAIN})|(?!{_PLAIN}){_KEY_CHAR})"
_KEY_PROOF = rf"\*{{0,3}}(?!\*)(?:{_KEY_STEP}{{0,16}}?{_KEY_SHOWS}|(?!{_KEY_ROW}){_KEY_STEP}{{0,40}}?{_KEY_SHOWS})"
# In a sentence no colon tells where the password begins, so it has to look like one: with a symbol (Kedi2024!x), with
# digits between letters (a7bc9d), as a word and a longer number (kedi2024), as eight or more letters and digits, as three
# groups of six (what a password manager suggests), or as letters and digits at the end.
_LETTER = r"[a-zçğıİöşü]"
_TERM = (r"(?:1password|[0-9]{1,4}[a-zçğıİöşü]{4,20}|(?:sha|aes|rsa|md|base|utf|rfc|iso|hmac|pbkdf|argon|blake|hs|rs|es|ps|x|ed|curve|secp|p|cp|windows|office|oauth|web|html|css|http|ipv"
         rf"|v|level|type|version|python|php|ubuntu|ios|cve|tls|ssl)[\-_]?[0-9]{{1,5}}(?:[a-zıİ]{{1,4}}[0-9]?)?)(?:[\-/']{_LETTER}{{1,20}}){{0,3}}[!?]{{0,3}}{_STOP}")
_SENTENCE_CHAR = rf"(?:(?![.,;:?](?:\s|$)|\)[.,;:?]{{0,2}}(?:\s|$)|\*{{1,3}}(?:[\s.,;:]|$)){_CHAR})"
_LIKE_A_PASSWORD = (
    rf"(?!{_PLACEHOLDER}|{_TERM}|{_ADDRESS}|{_PATH}|/|\$[a-zıİ_][a-z0-9ıİ_]{{0,60}}{_STOP}|%[0-9]|[a-zıİ]{{1,10}}#[0-9]{{1,6}}{_STOP})"
    rf"(?={_SENTENCE_CHAR}{{0,60}}?{_LETTER})(?={_SENTENCE_CHAR}{{0,60}}?[0-9])"
    rf"(?={_SENTENCE_CHAR}{{0,60}}?(?:[!@#$%^&+~]|[*?](?=[a-z0-9ıİ])|[a-zıİ][0-9]{{1,20}}[a-zıİ]{{1,20}}[0-9])|{_LETTER}{{2,30}}[0-9]{{3}}"
    rf"|(?:{_LETTER}|[0-9]){{8,60}}{_STOP}|(?:{_LETTER}|[0-9]){{6}}(?:-(?:{_LETTER}|[0-9]){{6}}){{2}}{_STOP}|(?:{_LETTER}|[0-9]){{6,60}}(?:[\x60\"]|'(?!{_LETTER})|[.,;!?)*]{{0,3}}(?:[\r\n]|$)|[.,;]\s))"
    rf"({_SENTENCE_CHAR}{{6}}[^\s\x60'\",{{.;:?)*]*(?:{_SENTENCE_CHAR}[^\s\x60'\",{{.;:?)*]*)*)"
)
# A word of a seed phrase, unless it is one that only a sentence has: none of these is in the word list of the wallets.
_WORD = (r"(?!(?:the|and|are|for|with|not|has|had|but|from|your|our|which|was|were|been|its|his|her|their|them|these|those|than|after|could|should|would"
         r"|some|most|many|each|every|everyone|without|within|through|unless|while|who|why|how|does|did|out|down|take|taken|made|makes|store|stored|paste"
         r"|nobody|user|users|uses|using|words|wallet|names)(?![a-zıİ]))[a-zıİ]{3,8}(?![a-z0-9ıİ]|['\"]\s{0,2}:)")
# What stands before a word in a list: "1. ", "- "
_POINT = r"(?:(?:[0-9]{1,2}[.):]?|[*+\-])\s{0,3})?"
# A private key without its END line (_key_length). Its rows are made of these signs, whatever a log, a listing or code puts
# around them.
_KIND = r"(?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?"
_SIGN = r"[A-Za-z0-9+/=]"
# All keys of a kind begin with the same signs: DER with M, OpenSSH with b3BlbnNz, PGP with l or x. Those of PGP are few, so in
# the middle of a row a digit has to follow. One with a password in the older form can begin with any sign, but DEK-Info stands
# before it.
_FIRST_ROW = (rf"(?:(?:MII(?![BC]IjANBgkq)[A-P]|MI[E-H]{_SIGN}(?:Ag|M[A-P])|M[A-H]{_SIGN}CAQ|b3BlbnNz)[A-Za-z0-9+/=\\%]{{4,}}|DEK-Info: ?[A-Z0-9\-]{{3,20}},[0-9A-Fa-f]{{4,}}"
              rf"|(?:l[Q-Za-f]{_SIGN}{{2}}B[A-P]|xc{_SIGN}{{2}}B[A-P]|(?:l[FHI]|x[U-X]){_SIGN}E[Q-Zab])(?:(?<![A-Za-z0-9+/]{{7}})|(?<=\\[nr][A-Za-z0-9+/]{{6}})|(?={_SIGN}{{0,50}}[0-9+/]))[A-Za-z0-9+/=\\%]{{6,}})")
# What is no row of a key: a path (a part in small letters before a slash), a name in code (KeyReaderV2Test), an address on a
# chain, a part of a host name, the hash of a package or a host, and a public key. In a name each row of digits is read
# in one way only: in parts of one to four, the time doubled with every digit.
_A_PATH = rf"(?:{_SIGN}{{0,60}}?/)?[a-z]{{3,}}/"
_A_NAME = (rf"(?:[A-Z]{{1,3}}[0-9]{{2,}}|(?:[A-Z]{{0,8}}[a-z]{{2,}}|[A-Z]{{1,3}}[0-9]+(?![0-9]))"
           rf"(?:[A-Z]{{1,8}}[a-z]{{2,}}|[A-Z]{{1,3}}[0-9]+(?![0-9])|[0-9]+(?![0-9]))+)(?!{_SIGN})")
_NO_NAME = rf"(?<!{_SIGN})(?<!\.)(?<!sha[0-9]{{3}}-)(?<!SHA256:)(?<!sha256=\")(?<!h1:)(?!0x|AAAA[A-Z][23]|MII[BC]IjANBg|MFkwEwYH|MHYwEAYH|MCowBQYD|{_A_PATH}|{_A_NAME})"
# A row of a key that begins in another way: letters of both cases and digits all over. A shorter one counts near the header.
_LONG_ROW = (rf"{_NO_NAME}(?={_SIGN}{{60}}|(?={_SIGN}{{40}}){_SIGN}{{0,60}}[+/=])(?={_SIGN}{{0,60}}[A-Z])(?={_SIGN}{{0,60}}[a-z])"
             rf"(?=(?:{_SIGN}{{0,60}}?[0-9][A-Za-z+/]){{3}}){_SIGN}+")
_NEAR_ROW = rf"{_NO_NAME}(?={_SIGN}{{20}})(?=(?:{_SIGN}{{0,30}}?[0-9][A-Za-z+/]){{2}})(?=(?:{_SIGN}{{0,30}}?[a-z][A-Z]){{2}}){_SIGN}+"
# A key in groups of the same length: MIIE vQIB ADAN
_GROUP = r"[A-Za-z0-9+/]"
_GAP = r"[ \t:|\-\r\n]{1,4}"
_GROUPS = (rf"(?<!{_SIGN})(?=(?:{_GROUP}{{4}}{_GAP}){{6}}|(?:{_GROUP}{{5}}{_GAP}){{6}}|(?:{_GROUP}{{6}}{_GAP}){{6}}|(?:{_GROUP}{{8}}{_GAP}){{6}}|(?:{_GROUP}{{10}}{_GAP}){{6}})"
           rf"(?=[^\r\n]{{0,60}}[0-9])(?=[^\r\n]{{0,60}}[a-z][A-Z])(?:{_GROUP}{{4,10}}{_GAP}){{6,}}(?:{_GROUP}{{1,10}}(?!{_SIGN}))?")
# What can only be a part of a key, once one has begun: letters of both cases and digits, or a mix of cases that no word has.
_PART = r"[A-Za-z0-9+=]"
_KEY_PART = (rf"(?<!{_PART})(?!{_A_NAME})(?:(?={_PART}{{12}})(?={_PART}{{0,60}}[0-9])(?={_PART}{{0,60}}[A-Z])(?={_PART}{{0,60}}[a-z])|(?={_SIGN}{{12}})(?=(?:{_SIGN}{{0,12}}?[a-z][A-Z]){{3}})"
             rf"|(?=[A-Za-z0-9+/]{{2,80}}==(?!{_SIGN}))|(?=[^\r\n]{{0,60}}[0-9])(?={_SIGN}{{4,24}}(?:\*{{2,}}|\.{{3,}}|…|•{{2,}}){_SIGN}{{4,24}}){_SIGN}+[*.…•]+){_SIGN}+")
_SHORT_PART = rf"(?<!{_SIGN})(?={_SIGN}{{0,30}}[A-Za-z])(?={_SIGN}{{0,30}}(?:[0-9+]|[a-z][A-Z]|[A-Z]{{2}}[a-z]|==)){_SIGN}{{4,}}"
_IN_A_LINE = r"(?:[^\r\n\\]|\\(?![nr]))"
# The end of a line, a real one or one that is written out, and what stands around a row that is alone in its line.
_AROUND = r"[ \t\x60'\",;)\]}|\\]{0,80}"
_BREAK = rf"(?:(?:(?:\\{{1,8}}r)?\\{{1,8}}n|\\{{1,8}}r|(?:%0[Dd])?%0[Aa]|<br ?/?>)(?:{_AROUND}\+?(?:\r\n?|\n))?|{_AROUND}\+?(?:\r\n?|\n))"
_BEFORE = r"[ \t\x60'\">|]{0,40}(?:[0-9]{1,6}[:|.) \t→][ \t\x60'\">|]{0,8})?-?"
_AFTER = (rf"(?!{_SIGN})(?={_AROUND}\+?(?:\\{{1,8}}[nr]|%0[AaDd]|<br|[\r\n]|\.\.|…|(?![\s\S])|{_QUOTE}\s{{0,3}}[,;)\]}}]"
          r"|[\[(<][ .…]{0,3}(?:[Tt]runc|TRUNC|[Cc]ut|CUT|[Rr]edact|REDACT|[Ss]nip|[Oo]mit|[0-9.…]))|-----)")
_NO_ROW = rf"(?:(?:[A-Z]?[a-z]{{1,15}}|[A-Z]{{2,15}}|[0-9]+|[0-9a-f]{{7,12}}|[0-9a-f]{{40}}|[0-9a-f]{{64}}|{_A_NAME}){_AFTER}|{_A_PATH})"
# Behind the last part: a sign that is written out (\/, \u002B, %2B), the rows below that are alone in their line, and a short
# last one in the same line or in the next two.
_LAST_PART = (rf"(?:(?<={_SIGN})(?:\\{{1,8}}(?![nrt])|%){_SIGN}+|(?<={_SIGN}){_BREAK}{_BEFORE}{_SIGN}+{_AFTER}|(?<={_SIGN})[ \t|,;_#~\x60'\"\\]{{1,8}}{_SIGN}+{_AFTER}"
              rf"|(?<={_SIGN})(?:[^A-Za-z0-9+/=\r\n\\]{{1,9}}[0-9]{{1,4}})?[^A-Za-z0-9+/=\r\n\\]{{1,40}}{_SHORT_PART})*"
              rf"(?:{_IN_A_LINE}{{0,4000}}(?:[\r\n]{{1,4}}|\\{{1,8}}[nr]){_IN_A_LINE}{{0,4000}}{_SHORT_PART}){{0,2}}")
# A key that begins in no known way: its rows are glued to the header, or stand alone below it.
_ROWS_ALONE = (rf"(?:{_SIGN}{{4,}})?(?:(?<={_SIGN}){_BREAK}{_BEFORE}{_SIGN}+{_AFTER}|{_BREAK}{{1,4}}{_BEFORE}(?!{_NO_ROW}){_SIGN}+{_AFTER}"
               rf"|(?<={_SIGN}{{16}})[ \t|,;_#~\x60'\"\\]{{1,8}}(?:{_SIGN}{{20,}}|{_SIGN}+{_AFTER})|{_BREAK}{_BEFORE}(?:Proc-Type|DEK-Info): [^\r\n\\]{{0,200}})*")

# Pattern catalog. Order matters for `re.sub` chaining — most specific first.
_PATTERNS = [
    # Anthropic API keys (sk-ant-...)
    ("anthropic", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{40,}\b")),
    # OpenAI project, service account and admin API keys (sk-proj-...)
    ("openai_project", re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}\b")),
    # GitHub personal access tokens, and those of apps and logins (gho_, ghs_, ghu_, ghr_)
    ("github_pat", re.compile(r"\bgh[oprsu]_[A-Za-z0-9]{36,}\b")),
    # GitHub fine-grained PATs
    ("github_fg", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    # Slack bot tokens
    ("slack_bot", re.compile(r"\bxoxb-[0-9]{10,}-[0-9]{10,}-[A-Za-z0-9]{20,}\b")),
    # Slack user, app and refresh tokens
    ("slack", re.compile(r"\b(?:xox[aeprs]|xapp)-[A-Za-z0-9\-]{20,}\b")),
    # Telegram bot tokens (number:35 characters)
    ("telegram_bot", re.compile(r"\b[0-9]{8,10}:[A-Za-z0-9_\-]{35}\b")),
    # xAI, Perplexity, Groq, Hugging Face, npm, GitLab
    ("vendor_key", re.compile(
        r"\b(?:(?:xai|pplx)-[A-Za-z0-9]{40,}|(?:gsk|hf|npm)_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_\-]{20,})\b"
    )),
    # OpenAI generic, and the vendors that took over its form (32 characters)
    ("openai", re.compile(r"\bsk-[A-Za-z0-9]{32,}")),
    # OpenRouter, Kimi, ElevenLabs, SendGrid, Notion, Linear, DigitalOcean, webhook secrets, Google OAuth
    ("vendor_key", re.compile(
        r"\b(?:sk-or-(?:v[0-9]-)?[A-Za-z0-9]{40,}|sk-kimi-[A-Za-z0-9_\-]{32,}|sk_[0-9a-f]{48,}|SG\.[A-Za-z0-9_\-]{16,32}\.[A-Za-z0-9_\-]{32,64}"
        r"|ntn_[A-Za-z0-9]{40,}|lin_(?:api|oauth)_[A-Za-z0-9]{32,}|do[opr]_v1_[0-9a-f]{64}|whsec_[A-Za-z0-9+/]{24,}={0,2}|GOCSPX-[A-Za-z0-9_\-]{24,})"
    )),
    # Azure client secrets (3 characters, a digit, Q~, 31 to 34 characters)
    ("azure", re.compile(r"(?<![A-Za-z0-9_.~\-])[A-Za-z0-9_.~\-]{3}[0-9]Q~[A-Za-z0-9_.~\-]{31,34}")),
    # Discord bot tokens: the number of the bot in base64 begins with M, N or O
    ("discord", re.compile(
        r"(?<![A-Za-z0-9_.\-])(?=[A-Za-z0-9_.\-]{0,75}[0-9])[MNO][A-Za-z0-9_\-]{22,27}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,45}"
    )),
    # Whoever has the address of a webhook can post to it
    ("webhook", re.compile(
        r"https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9_\-/]{20,}"
        r"|https://(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/(?:v[0-9]{1,2}/)?webhooks/[0-9]{5,25}/[A-Za-z0-9_\-]{20,}"
    )),
    # AWS access keys (AKIA / ASIA)
    ("aws_access", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    # AWS secret keys (40-char base64-ish, only when preceded by aws_secret context)
    ("aws_secret", re.compile(
        r"(?i)aws[_\-]?secret[_\-]?(?:access[_\-]?)?key\s*[=:]\s*['\"]?([A-Za-z0-9/+=]{40})['\"]?"
    )),
    # Bearer tokens in headers (HTTP auth schemes are case-insensitive per RFC 7235)
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-.]{20,}\b")),
    # Basic is name and password in base64. After "Authorization:" it is anything but a word or a placeholder in capitals,
    # elsewhere it has the exact form of base64 with small and capital letters and a digit or a padding.
    ("basic", re.compile(
        r"((?:[Aa]uthorization|AUTHORIZATION)[\x60*'\"]{0,4}\s{0,5}[:=]\s{0,5}[\x60'\"]{0,2}(?:[Bb]asic|BASIC)\s{1,5})"
        r"(?!(?:[A-Za-z]?[a-z]{1,40}|[A-Z0-9_]{1,40})(?![A-Za-z0-9+/=_\-]))([A-Za-z0-9+/_\-]{6,}={0,2})"
    )),
    ("basic", re.compile(
        r"(\b(?:[Bb]asic|BASIC)[ \t]{1,5})(?![A-Z]?[a-z]{2,30}(?:/?[A-Z][a-z]{2,30}|/[a-z]{2,30}){0,6}[0-9]{0,4}(?![A-Za-z0-9+/=]))"
        r"(?=[A-Za-z0-9+/]{0,200}[a-z])(?=[A-Za-z0-9+/]{0,200}[A-Z])(?=[A-Za-z+/]{0,200}[0-9=])"
        r"((?:[A-Za-z0-9+/]{4}){3,}(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=|[A-Za-z0-9+/]{4})(?![A-Za-z0-9+/=_\-]))"
    )),
    # curl -u name:password, but not "docker run -u 1000:1000" behind it
    ("curl_user", re.compile(
        rf"(\b[Cc]url\b(?:(?![Cc]url|(?:&&|[|;])\s)(?:[^\n\\]|\\\n?)){{0,400}}?\s(?:-[A-Za-z]{{0,5}}u|--user)[\s=]{{0,3}}\\{{0,3}}['\"]?(?![0-9]{{1,6}}:[0-9]{{1,6}}{_STOP})[^\s:'\"\\]{{0,80}}:)"
        rf"(?!\$[A-Za-z_({{]|<[^<>\n]{{1,80}}>|\[REDACTED:)({_KEY_CHAR}{_KEY_REST})"
    )),
    # JWT (three base64url segments). Inside of a row a start ends before the next one, or "eyJ-eyJ-eyJ-" is read again and again.
    ("jwt", re.compile(r"(?:(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]+|\beyJ(?=[A-Za-z0-9_\-])[A-Za-z0-9_]*(?:-(?!eyJ)[A-Za-z0-9_]*)*)\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")),
    # Google API keys (AIza…)
    ("google_api", re.compile(r"\bAIza[A-Za-z0-9_\-]{35}\b")),
    # Stripe secret / restricted keys (sk_live_/sk_test_/rk_live_/rk_test_)
    ("stripe", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b")),
    # PEM private-key blocks (RSA/EC/OpenSSH/DSA/PKCS#8-ENCRYPTED/PGP), multi-line. `ENCRYPTED` covers PKCS#8 (ssh-keygen -m
    # PKCS8 / OpenSSL encrypted keys), ` BLOCK` GPG armored keys. This finds the header, and _key_length says how far it goes.
    ("pem_private_key", re.compile(rf"-----BEGIN {_KIND}-----")),
    # Addresses carrying inline credentials (scheme://user:pass@host, or redis://:pass@host).
    # Requires the `:pass@` segment so credential-free URIs are left alone. A password can hold almost anything here.
    ("db_uri", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqps?)://"
        r"[^:\s/@]*:[^@\s/]+@[^\s'\"]+"
    )),
    # On the web a port is more common than a password, and an e-mail address can follow it on the same line:
    # {"url":"http://localhost:3000","email":"me@x.org"}.
    ("db_uri", re.compile(
        r"\bhttps?://[^:\s/@]*:(?![0-9]{1,5}[,;&'\"<>|?#()])[^@\s/\"<>]+@[^\s'\"]+"
    )),
    # A seed phrase: 12 to 24 words, also numbered or in a list.
    ("seed_phrase", re.compile(
        rf"(?i)((?:(?:seed|recovery|secret)[_\- ]?(?:phrase|words)|mnemonic(?:[_\- ]?phrase)?|kurtarma[_\- ](?:kel[iıİ]meler[iıİ]|[iıİ]fades[iıİ])[a-zıİ]{{0,4}}|g[iıİ]zl[iıİ][_\- ]kel[iıİ]meler[a-zıİ]{{0,5}})"
        rf"(?:[ \t]?\([^()\n]{{1,20}}\))?[\x60*'\"\\]{{0,9}}\s{{0,9}}(?:[=:]|is[\s:])(?:[ \t]?[|>][+\-]?)?[\s\x60*'\"\[\\]{{0,20}})"
        rf"({_POINT}{_WORD}(?:(?:[\s,;]{{1,6}}|\\?{_QUOTE},\s{{0,6}}\\?{_QUOTE}){_POINT}{_WORD}){{11,23}})"
    )),
    # The private key of a wallet: 64 hex characters
    ("generic", re.compile(
        r"(?i)((?:[öo]zel[_\- ]?anahtar[a-zçğıİöşü]{0,6}|pr[iıİ]vate[_\- ]?key)[\x60*'\"]{0,9}\s{0,9}(?:[=:]|is\s)?[\s\x60*'\"]{0,20})"
        r"((?:0x)?[0-9a-f]{64}(?![0-9a-z]))"
    )),
    # The next rules share a label: the keyword stays, the value goes.
    # A password can be short and hold any character. It has a digit, or a symbol that is not at its end. What stays:
    # a plain word ("password: required!"), an address, and code: "=${NAME}", "=$NAME", ": *alias", ": !secret name", "=hash(x1)".
    ("generic", re.compile(
        rf"(?i)((?:password|passwd|passphrase|parola|[şs][iıİ]fre)[a-zçğıİöşü]{{0,3}}{_IS})(?!{_NO_PASSWORD}){_A_PASSWORD}"
    )),
    # DB_PASS and pwd. The shell keeps a folder in PWD, a test run counts what did pass, and a renderer has passes.
    ("generic", re.compile(
        rf"(?i)((?:(?<!render)(?<!multi)(?<!single)(?<!first)(?<!second)(?<!last)(?<!next)(?<!high)(?<!low)(?<!band)(?<!all)(?<!does)(?<!did)(?<!must)(?<!boarding)[_\-]pass"
        rf"|(?<!old)pwd(?!{_IS}(?:[a-z0-9ıİ_.\-]{{1,30}}/){{1,8}}[a-z0-9ıİ_.\-]{{0,30}}{_STOP})){_IS})(?!{_NO_PASSWORD}|{_DATE}|(?![0-9]{{1,20}}{_STOP})(?:{_COUNT})|[~.]{{0,2}}/|[a-zıİ]:\\|\$[a-zıİ_][a-z0-9ıİ_]{{0,60}}(?:/|{_STOP})){_A_PASSWORD}"
    )),
    # client_secret, SECRET_KEY, ACCESS_TOKEN: names that end like this. The value has a letter, and a digit or a symbol inside.
    ("generic", re.compile(
        rf"(?i)((?:(?:ap[iıİ]|access|pr[iıİ]vate|secret)[_\- ]?key|secret|{_TOKEN}|g[iıİ]zl[iıİ][_\- ]?anahtar)(?!{_QUOTE}{{0,2}}\s{{0,3}}(?:::|=>)|[\x60*'\"]{{0,9}}\s{{0,40}}:{_ALIAS}){_IS})"
        rf"(?!\*{{0,3}}(?:{_NO_KEY}))(?={_KEY_CHAR}{{0,200}}?[a-zıİ])(?={_KEY_PROOF})"
        rf"([a-z0-9ıİ_\-.~%+/=]{{8,200}}(?={_NEXT_NAME})|{_KEY_CHAR}{{8}}{_KEY_REST})"
    )),
    # DB_PASSWORD, XAI_API_KEY, api-key-prod: keywords inside of a longer name. The value has letters
    # and digits, unlike a word or a count. A name that says something about the key (api_key_path) keeps its value.
    ("generic", re.compile(
        rf"(?i)((?:(?:ap[iıİ]|access|pr[iıİ]vate|secret)[_\- ]?key|password|passwd|secret|{_TOKEN})"
        r"(?![a-z0-9ıİ_\-]{0,30}[_\-](?:path|f[iıİ]le|d[iıİ]r|folder|url|endpo[iıİ]nt|name|env|ref|type|model|vers[iıİ]on|at|exp[iıİ]res|exp[iıİ]ry)[\x60*'\"]*\s*[=:])(?:[_\-][a-z0-9ıİ_\-]{1,30})?"
        rf"[\x60*'\"]{{0,9}}\s{{0,40}}[=:](?!{_ALIAS}){_IS_LONG})(?!{_NO_LONG_KEY})(?=[a-zıİ_\-+=/.]{{0,200}}[0-9])(?=[0-9_\-+=/.]{{0,200}}[a-zıİ])(?=[a-z0-9ıİ_\-+=/.]{{12}})"
        rf"([a-z0-9ıİ_\-.~%+/=]{{12,200}}(?={_NEXT_NAME}|\){{1,3}}(?:[\s.,;:]|$))|{_KEY_CHAR}{{12}}{_KEY_REST})"
    )),
    # Generic `api_key=...`, `password=...`, `secret=...` — fallback catch.
    # Bilingual (EN + TR) credential keywords per the B12 language rule.
    # Limit length so we don't redact short config keys without secret payload.
    ("generic", re.compile(
        rf"(?i)((?<![a-z0-9_ıİçğöşü])(?:(?:ap[iıİ][_\-]?key|secret|{_A_TOKEN}|g[iıİ]zl[iıİ][_\- ]?anahtar)[\x60*'\"]*\s*[=:](?!{_ALIAS}|{_IS_LONG}(?:{_NO_LONG_KEY}))"
        rf"|(?:password|passwd|parola|[şs][iıİ]fre)[\x60*'\"]*\s*[=:](?!{_IS_LONG}{_LONG_CALL}))[\s\x60*'\"]*)(?=[a-z0-9ıİ_\-+=/.]{{12}})"
        rf"([a-z0-9ıİ_\-.~%+/=]{{12,200}}(?={_NEXT_NAME}|\){{1,3}}(?:[\s.,;:]|$))|{_KEY_CHAR}{{12}}{_KEY_REST})"
    )),
    # "The password of the staging server is ...", "kullanıcı adı admin, şifresi ..."
    ("generic", re.compile(
        rf"(?i)((?<![a-z0-9_çğıİöşü])(?:(?:password|passwd|passphrase|pwd)(?:[ \t]{{1,3}}(?:of|for|to|on|in|at)[ \t](?:[^\n.!?]|[.!?](?!\s)){{1,40}}?)?[ \t]{{1,3}}is(?:[ \t]{{1,3}}now)?:?"
        rf"|(?:parola|[şs][iıİ]fre)(?:s[iıİ](?:n[iıİ])?|m[iıİ]z|n[iıİ]z|y[iıİ]|m|n)?)[ \t]{{1,3}}[\x60*'\"(]{{0,4}}){_LIKE_A_PASSWORD}"
    )),
]


def _replace(label: str):
    """Build a re.sub replacement that respects single-group patterns."""
    def repl(m):
        # For patterns with a captured secret group (aws_secret, generic),
        # keep the prefix and only mask the value.
        if m.groups():
            prefix = m.string[m.start():m.start(m.lastindex or 1)]
            return prefix + f"[REDACTED:{label}]"
        return f"[REDACTED:{label}]"
    return repl


_END_LINE, _BEGINS, _NEARBY, _LONG, _NEXT_PART, _LAST, _ALONE = (re.compile(rule) for rule in (
    rf"-----END {_KIND}(?:-----)?", rf"{_FIRST_ROW}|{_LONG_ROW}|{_GROUPS}", _NEAR_ROW, _LONG_ROW, rf"{_KEY_PART}|{_GROUPS}", _LAST_PART, _ROWS_ALONE))


def _key_length(body):
    """How much of the text between the header of a private key and the next header belongs to the key.

    With an END line, all up to there. A block that was cut off has none. When a key begins behind the header, all goes up to
    its last part, with what stands between its rows. Otherwise a sentence has only named the first line of a key file, and it
    stays. In steps, since one rule for all of it would be given up without a word by the runtime of the plugin in a long text."""
    whole = _END_LINE.search(body)
    if whole:
        return whole.end()
    first = _BEGINS.search(body)
    if not first:
        first = _NEARBY.search(body)
        if not first or first.start() > 120:
            return _ALONE.match(body).end()
    end = first.end()
    while True:
        part = _NEXT_PART.search(body, end)
        if not part or part.start() - end > 1000:   # only a whole row counts that far away
            part = _LONG.search(body, end)
        if not part:
            return _LAST.match(body, end).end()
        end = part.end()


def _hide_private_keys(text, header):
    out, done = [], 0
    for found in header.finditer(text):
        stop = text.find("-----BEGIN ", found.end())
        out += [text[done:found.start()], "[REDACTED:pem_private_key]"]
        done = found.end() + _key_length(text[found.end():stop if stop >= 0 else len(text)])
    return "".join(out) + text[done:]


def scrub(content: str) -> str:
    """Return content with known secret patterns redacted.

    Honors `B12_DISABLE_PII_SCRUB=1` env var as an explicit opt-out for
    callers who want raw capture (rare; usually for daemon debug).
    """
    if not content:
        return content
    if os.environ.get("B12_DISABLE_PII_SCRUB", "").lower() in ("1", "true", "yes"):
        return content
    out = content
    for label, pat in _PATTERNS:
        out = _hide_private_keys(out, pat) if label == "pem_private_key" else pat.sub(_replace(label), out)
    return out


def scrub_all(value, names=()):
    """The same value with every text in it scrubbed, however deep it lies in lists and dicts. The names of the fields around
    it count too: {"password": "..."}, {"passwords": {"prod": "..."}}."""
    if isinstance(value, str):
        for name in dict.fromkeys(name[-200:] for name in names):   # what stands further ahead in a name says nothing about the value
            named = scrub(f"{name}: {value}")
            value = named[len(name) + 2:] if named.startswith(f"{name}: ") else value
        return scrub(value)
    if isinstance(value, (list, tuple, set)):
        return [scrub_all(item, names) for item in value]
    if isinstance(value, dict):
        return {scrub(str(name)): scrub_all(item, (*names, str(name))) for name, item in value.items()}
    return value


if __name__ == "__main__":   # a filter for text, with --json for one JSON value, whose quotes the rules would not respect
    import json
    import sys
    text = sys.stdin.buffer.read().decode("utf-8", "replace")
    text = json.dumps(scrub_all(json.loads(text)), ensure_ascii=False) if "--json" in sys.argv else scrub(text)
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
