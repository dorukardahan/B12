// PII / secret scrubber for the OpenCode plugin write path.
//
// FAITHFUL PORT of scripts/b12_pii_scrubber.py — KEEP THE TWO IN SYNC. Any pattern
// added/changed there must be mirrored here (and vice-versa); scripts/tests/test_opencode_scrubber.py
// runs the same examples through both. Like the Python module, this
// redacts matches to `[REDACTED:<label>]` BEFORE a row is persisted, and honors the
// `B12_DISABLE_PII_SCRUB=1` opt-out. Conservative by design — false positives beat
// leaks.

export const IMPORTANCE_BASELINE = 0.5;

interface SecretPattern {
  label: string;
  re: RegExp;
}

// The parts of the rules for a value after a name. b12_pii_scrubber.py holds the same text, and JavaScript decides what may
// stand here: \x60 is the backtick, and `ıİ` stands beside `a-z` because JavaScript folds neither of them. Every repetition is
// bounded, or is the last part of its rule, so that a long row of the same character costs no time.
const QUOTE = String.raw`[\x60'\"]`;
// What follows a quote that closes the value. Any other quote belongs to the value.
const CLOSED =
  String.raw`(?:[\x60'\"*,;:.)}\]>]{0,6}(?:\s|$)|[,;:)}\]>]{1,4}\\{0,3}[\x60'\"{\[<]|/?>|\)[.;,)\]]` +
  String.raw`|[,;&]\s?[a-zıİ_]{2,30}[=:]|\\[nrt])`;
// What follows a word that is the whole value.
const STOP = String.raw`(?=[;,.:)}\]>*]{0,6}(?:\s|$|\\[nrt]|\\{0,3}${QUOTE}${CLOSED}))`;
// The next name in JSON without blanks: {"password":null,"port":5432}.
const NEXT = String.raw`\\{0,3}[\x60'\"][a-z0-9ıİ_.$ \-]{1,40}\\{0,3}[\x60'\"]\s{0,3}:`;
// One character of a password, and one of a key: that one also ends before ", " and before ",user=".
const CHAR = String.raw`(?:[^\s\x60'\",{]|[,{](?!${NEXT})|${QUOTE}(?!${CLOSED}))`;
const KEY_CHAR =
  String.raw`(?:[^\s\x60'\"\\,;{]|[,;](?!\s|$|${NEXT}|[a-zıİ_][a-z0-9ıİ_]{1,30}[=:])|{(?!${NEXT})` +
  String.raw`|\\(?!\\{0,3}${QUOTE}${CLOSED})|${QUOTE}(?!${CLOSED}))`;
// The rest of a value. One step takes some special signs and the whole row of ordinary ones behind them: Bun counts the steps of
// a group, and gives a rule up without a word when there are more than about 16,000. Then a long value and the keys behind it would
// stay readable in the plugin. Nothing may follow these parts in a rule, since a row could be read in many ways.
const REST = String.raw`[^\s\x60'\",{]*(?:(?:[,{]+(?!${NEXT})|${QUOTE}+(?!${CLOSED}))[^\s\x60'\",{]*)*`;
const KEY_REST =
  String.raw`[^\s\x60'\"\\,;{]*(?:(?:[,;]+(?!\s|$|${NEXT}|[a-zıİ_][a-z0-9ıİ_]{1,30}[=:])|{+(?!${NEXT})` +
  String.raw`|\\+(?!\\{0,3}${QUOTE}${CLOSED})|${QUOTE}+(?!${CLOSED}))[^\s\x60'\"\\,;{]*)*`;
// Between the name and the value. Markdown and JSON put quotes, backticks or asterisks around the colon. ${NAME:-value} is a variable.
const IS = String.raw`[\x60*'\"]{0,9}\s{0,40}(?:=|:(?![\-=?+][^\s{}\x60'\"]{0,80}\}))[\s\x60'\"]{0,40}(?:\*{1,3}[\s\x60'\"]{1,20}){0,4}(?![\s\x60'\"]|\*{1,3}[\s\x60'\"])`;
// The same for the two older rules, without a YAML alias. A word that an asterisk closes too is in italics, and no alias.
const IS_LONG = String.raw`[\s\x60*'\"]{0,40}`;
const ALIAS = String.raw`[ \t]{1,9}\*[a-zıİ_][a-z0-9ıİ_]{0,60}(?![;,.:)}\]>]{0,5}\*)${STOP}`;
// get_token(1), os.environ["KEY_1"], Map<string,int>: a name and a pair of brackets, with nothing glued to its end. Each
// character can be read in one way only, or a line that does not fit in the end would take minutes: brackets come in pairs,
// and of the two forms for a blank never both match.
const ARGUMENT =
  String.raw`(?:\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[^\s()\[\]'\"]` +
  String.raw`|(?<=[,=+|:*/?&%<>\-])\s{1,30}(?!\s)|(?<![,=+|:*/?&%<>\-\s])\s(?=[=+|*/?&%<>:\-]))`;
const ARGUMENTS = String.raw`(?:${ARGUMENT}|\(${ARGUMENT}{0,80}\)|\[${ARGUMENT}{0,80}\]){0,200}`;
const BRACKETS = String.raw`(?:\(${ARGUMENTS}\)|\[${ARGUMENTS}\]|<(?:[a-z0-9ıİ_.,|?\[\] ]|<[a-z0-9ıİ_.,|?\[\] ]{0,60}>){0,60}>)`;
const NAME = String.raw`[a-zıİ_]{1,40}(?:[0-9]{1,3}[a-zıİ_]{1,40}){0,2}[0-9]{0,3}`;
const CALL = String.raw`${NAME}(?:\.${NAME}){0,5}${BRACKETS}(?:\.${NAME}|${BRACKETS}){0,5}${STOP}`;
// self.get_token(x), hash_password(x): the longer rules skip a call only when its name has more than one part.
const PARTS = String.raw`_{0,2}[a-zıİ]{2,30}[0-9]{0,3}(?:[._]{1,2}[a-zıİ]{1,30}(?:[0-9]{1,3}[a-zıİ]{1,30})?[0-9]{0,3}){1,6}`;
const LONG_CALL = String.raw`${PARTS}(?:${BRACKETS}(?:\.${NAME}|${BRACKETS}){0,5}${STOP}|[(\[]\s{0,3}(?:[\r\n]|$))`;
// <your password>, ${NAME}, {{ name }}, {name}, f"{name}", $(command), %(name)s, and what was hidden already.
const IN_BRACES = String.raw`(?:\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[^\s{}'\"]|(?<=[,=+|:?{])\s{1,30}(?!\s)|(?<![,=+|:?{\s])\s(?=[|=+?:}]))`;
const PLACEHOLDER =
  String.raw`\[REDACTED:|r?fr?['\"][^\n'\"]{0,80}\{[a-zıİ_]|<[^<>\n\x60'\"]{1,80}>${STOP}|</[a-zıİ]|\$\(\s?[a-z0-9ıİ_./\-]{1,60}[\s)]|\$\{{1,2}\s?[a-zıİ_]|%\([a-zıİ_][a-z0-9ıİ_]{0,60}\)s` +
  String.raw`|[$#%@]?\{(?:${IN_BRACES}|\{${IN_BRACES}{0,60}\}){0,60}\}${STOP}`;
const DATE = String.raw`[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[t_ ][0-9]{2}:?[0-9]{2}(?::?[0-9]{2})?(?:\.[0-9]{1,9})?(?:z|[+\-][0-9]{2}:?[0-9]{2})?)?${STOP}|[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:z|am|pm)?${STOP}`;
const UNIT = String.raw`(?:[kmgbtxshd%$€£₺]|[kmg]i?b|ms|sec|min|px)?`;
// 128k, 12/12, $2.50/1M, 15$/MTok, 230ms(p50)
const COUNT =
  String.raw`[~+\-]?[$€£₺]?[0-9][0-9.,_]{0,20}${UNIT}(?:[/:+\-][$€£₺]?[0-9][0-9.,_]{0,20}${UNIT}){0,3}(?:/[a-zıİ]{1,6}[0-9]{0,3}|\([a-z0-9ıİ]{1,6}\))?${STOP}` +
  String.raw`|v?[0-9]{1,4}(?:\.[0-9x]{1,4}){1,3}(?:[.+\-]?[a-zıİ]{1,6}[.\-]?[0-9]{0,3})?${STOP}`;
const HOST = String.raw`(?:[a-zıİ]{1,25}[0-9]{0,3}(?:-[a-z0-9ıİ]{1,15}){0,4}\.){1,5}(?:com|org|net|io|dev|ai|app|co|cloud|edu|gov|local|internal|test|example|tr|de|uk)`;
const ADDRESS = String.raw`[a-zıİ][a-z0-9ıİ+.\-]{1,20}://|(?:[a-z0-9ıİ._+\-]{1,64}@)?${HOST}(?::[0-9]{1,5})?(?:/[^\s\x60'\"]{0,200})?${STOP}|localhost[:/]`;
const FOLDERS = String.raw`\.?[a-zıİ]{1,30}[0-9]{0,5}(?:[._\-/]{1,2}[a-zıİ]{1,30}[0-9]{0,5}|[._\-/][0-9]{1,5}){0,12}`;
const PATH =
  String.raw`[a-zıİ]:[\\/]|/(?:etc|home|users|usr|var|run|tmp|opt|srv|mnt|app|data|dev|private|library|volumes|root|workspace|keys|secrets|config|api)/` +
  String.raw`|(?:~|\.{1,2})/${FOLDERS}/?(?::[0-9]{1,6})?${STOP}` +
  String.raw`|id_(?:rsa|dsa|ecdsa|ed25519)(?:_[a-z0-9ıİ_]{1,30})?${STOP}` +
  String.raw`|/?${FOLDERS}\.(?:json|ya?ml|toml|ini|conf|cfg|env|pem|key|crt|pub|p12|txt|md|csv|log|html?|py|sh|js|ts|tsx|go|rs|rb|java)(?::[0-9]{1,6})?${STOP}`;
const ELSEWHERE = String.raw`(?:process|import\.meta)\.env\b|os\.environ\b`;
// some-word-2, src/auth/v2, settings.key_1: words with a short number. As short as this no key can be told from them.
const WORDS = String.raw`/?[a-zıİ]{2,30}[0-9]{0,2}(?:[._\-/][a-zıİ]{1,30}[0-9]{0,2}|[._\-/][0-9]{1,2}[a-zıİ]?){1,8}/?${STOP}`;
// The public address of a contract or an account on a chain, also as a link in Markdown. A private key has 64 hex characters,
// and one that was cut or wrapped after 40 is no address. It stays readable after the name of a token only: no public address
// stands after a name that holds "secret", "private key" or "API key", and there it can be the first part of a key.
const ACCOUNT = String.raw`\[?0x[0-9a-f]{40}(?!\.\.|…|\s{1,40}[0-9a-f]{24}(?![0-9a-z]))(?:${STOP}|(?=\]\(|&[a-zıİ_]{1,30}=))`;
const A_TOKEN = String.raw`token(?!(?:[_\-][a-z0-9ıİ_\-]{1,30})?[\x60*'\"]{0,9}\s{0,40}[=:]${IS_LONG}${ACCOUNT})`;
const TOKEN =
  String.raw`(?:(?:secret|pr[iıİ]vate[_\- ]?key|ap[iıİ][_\- ]?key)s?[a-z0-9ıİ_.\-]{0,30}(?: {1,2}[a-z0-9ıİ_.\-]{1,20}){0,2} {0,2}` +
  String.raw`token|${A_TOKEN})`;
// A key of 12 characters or more keeps the rules it had, except for what is certainly none.
const NO_LONG_KEY = String.raw`${DATE}|${ADDRESS}|${PATH}|${ELSEWHERE}|${LONG_CALL}`;
const NO_KEY =
  String.raw`${PLACEHOLDER}|${CALL}|${NO_LONG_KEY}|${COUNT}|${WORDS}|[$&][a-zıİ_][a-z0-9ıİ_]{0,60}${STOP}|%[a-zıİ_][a-z0-9ıİ_]{0,60}%${STOP}` +
  String.raw`|![a-zıİ_]{2,30}(?:\s|$)|[a-zıİ_.]{1,40}\)[.,;:)]|[a-z0-9ıİ_.~%+\-]{0,7}&[a-zıİ_]{2,30}=`;
// In an address and in a list a plain value ends before the next name.
const NEXT_NAME = String.raw`[&;,][a-zıİ_][a-z0-9ıİ_]{1,30}[=:]|\\[nrt]`;
const NO_PASSWORD =
  String.raw`https?://|(?:[$&]|\*(?![^\s*]{1,80}\*))[a-zıİ_]{1,60}(?=[;,.]{0,3}(?:[\s\x60'\"]|$))` +
  String.raw`|!(?:secret|vault|env|env_var|ref|sub|include|reference)\s` +
  String.raw`|\*{0,3}(?:${PLACEHOLDER}|${CALL})`;
// Ab(cd: a bracket between two letters counts like a symbol.
const BRACKET = String.raw`(?<=[a-zıİ])[(){}<>\[\]]{1,3}[a-zıİ]`;
// Letters and signs that prove nothing are passed in one step: this is what keeps a long row of names fast. Where three more
// names of the rule follow soon, as in "pwd=pwd=pwd=pwd=", each would read thousands of characters. There only a few steps count.
const PLAIN = String.raw`[^\s\x60'\"\\0-9!@#$%^&*+~?(){}<>\[\],;]`;
const PASSWORD_ROW = String.raw`(?:\S{0,100}?(?:pass(?:word|wd|phrase)?|pwd|parola|[şs][iıİ]fre)[a-zçğıİöşü]{0,3}[\x60*'\"]{0,9}[=:]){3}`;
const KEY_ROW = String.raw`(?:\S{0,100}?(?:key|secret|token|anahtar)[\x60*'\"]{0,9}[=:]){3}`;
const SHOWS = String.raw`(?:[0-9]|[!@#$%^&*+~?](?:[^\s\x60'\"]|${CHAR})|${BRACKET})`;
const STEP = String.raw`(?:${PLAIN}{1,200}(?!${PLAIN})|(?!${PLAIN})${CHAR})`;
const A_PASSWORD = String.raw`(?=(?:${PLAIN}{1,60}(?!${PLAIN})|(?!${PLAIN})${CHAR}){0,16}?${SHOWS}|(?!${PASSWORD_ROW})${STEP}{0,40}?${SHOWS})(${CHAR}{6}${REST}|[^\s\x60'\"]{6,})`;
const KEY_SHOWS = String.raw`(?:[0-9]|[!@#$%^&*+~?][a-z0-9ıİ]|${BRACKET})`;
const KEY_STEP = String.raw`(?:${PLAIN}{1,60}(?!${PLAIN})|(?!${PLAIN})${KEY_CHAR})`;
const KEY_PROOF = String.raw`\*{0,3}(?!\*)(?:${KEY_STEP}{0,16}?${KEY_SHOWS}|(?!${KEY_ROW})${KEY_STEP}{0,40}?${KEY_SHOWS})`;
// In a sentence no colon tells where the password begins, so it has to look like one: with a symbol (Kedi2024!x), with
// digits between letters (a7bc9d), as a word and a longer number (kedi2024), as eight or more letters and digits, as three
// groups of six (what a password manager suggests), or as letters and digits at the end.
const LETTER = String.raw`[a-zçğıİöşü]`;
const TERM =
  String.raw`(?:1password|[0-9]{1,4}[a-zçğıİöşü]{4,20}|(?:sha|aes|rsa|md|base|utf|rfc|iso|hmac|pbkdf|argon|blake|hs|rs|es|ps|x|ed|curve|secp|p|cp|windows|office|oauth|web|html|css|http|ipv` +
  String.raw`|v|level|type|version|python|php|ubuntu|ios|cve|tls|ssl)[\-_]?[0-9]{1,5}(?:[a-zıİ]{1,4}[0-9]?)?)(?:[\-/']${LETTER}{1,20}){0,3}[!?]{0,3}${STOP}`;
const SENTENCE_CHAR = String.raw`(?:(?![.,;:?](?:\s|$)|\)[.,;:?]{0,2}(?:\s|$)|\*{1,3}(?:[\s.,;:]|$))${CHAR})`;
const LIKE_A_PASSWORD =
  String.raw`(?!${PLACEHOLDER}|${TERM}|${ADDRESS}|${PATH}|/|\$[a-zıİ_][a-z0-9ıİ_]{0,60}${STOP}|%[0-9]|[a-zıİ]{1,10}#[0-9]{1,6}${STOP})` +
  String.raw`(?=${SENTENCE_CHAR}{0,60}?${LETTER})(?=${SENTENCE_CHAR}{0,60}?[0-9])` +
  String.raw`(?=${SENTENCE_CHAR}{0,60}?(?:[!@#$%^&+~]|[*?](?=[a-z0-9ıİ])|[a-zıİ][0-9]{1,20}[a-zıİ]{1,20}[0-9])|${LETTER}{2,30}[0-9]{3}` +
  String.raw`|(?:${LETTER}|[0-9]){8,60}${STOP}|(?:${LETTER}|[0-9]){6}(?:-(?:${LETTER}|[0-9]){6}){2}${STOP}|(?:${LETTER}|[0-9]){6,60}(?:[\x60\"]|'(?!${LETTER})|[.,;!?)*]{0,3}(?:[\r\n]|$)|[.,;]\s))` +
  String.raw`(${SENTENCE_CHAR}{6}[^\s\x60'\",{.;:?)*]*(?:${SENTENCE_CHAR}[^\s\x60'\",{.;:?)*]*)*)`;
// A word of a seed phrase, unless it is one that only a sentence has: none of these is in the word list of the wallets.
const WORD =
  String.raw`(?!(?:the|and|are|for|with|not|has|had|but|from|your|our|which|was|were|been|its|his|her|their|them|these|those|than|after|could|should|would` +
  String.raw`|some|most|many|each|every|everyone|without|within|through|unless|while|who|why|how|does|did|out|down|take|taken|made|makes|store|stored|paste` +
  String.raw`|nobody|user|users|uses|using|words|wallet|names)(?![a-zıİ]))[a-zıİ]{3,8}(?![a-z0-9ıİ]|['\"]\s{0,2}:)`;
// What stands before a word in a list: "1. ", "- "
const POINT = String.raw`(?:(?:[0-9]{1,2}[.):]?|[*+\-])\s{0,3})?`;
// A private key without its END line (_key_length). Its rows are made of these signs, whatever a log, a listing or code puts
// around them.
const KIND = String.raw`(?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?`;
const SIGN = String.raw`[A-Za-z0-9+/=]`;
// All keys of a kind begin with the same signs: DER with M, OpenSSH with b3BlbnNz, PGP with l or x. Those of PGP are few, so in
// the middle of a row a digit has to follow. One with a password in the older form can begin with any sign, but DEK-Info stands
// before it.
const FIRST_ROW =
  String.raw`(?:(?:MII(?![BC]IjANBgkq)[A-P]|MI[E-H]${SIGN}(?:Ag|M[A-P])|M[A-H]${SIGN}CAQ|b3BlbnNz)[A-Za-z0-9+/=\\%]{4,}|DEK-Info: ?[A-Z0-9\-]{3,20},[0-9A-Fa-f]{4,}` +
  String.raw`|(?:l[Q-Za-f]${SIGN}{2}B[A-P]|xc${SIGN}{2}B[A-P]|(?:l[FHI]|x[U-X])${SIGN}E[Q-Zab])(?:(?<![A-Za-z0-9+/]{7})|(?<=\\[nr][A-Za-z0-9+/]{6})|(?=${SIGN}{0,50}[0-9+/]))[A-Za-z0-9+/=\\%]{6,})`;
// What is no row of a key: a path (a part in small letters before a slash), a name in code (KeyReaderV2Test), an address on a
// chain, a part of a host name, the hash of a package or a host, and a public key. In a name each row of digits is read
// in one way only: in parts of one to four, the time doubled with every digit.
const A_PATH = String.raw`(?:${SIGN}{0,60}?/)?[a-z]{3,}/`;
const A_NAME =
  String.raw`(?:[A-Z]{1,3}[0-9]{2,}|(?:[A-Z]{0,8}[a-z]{2,}|[A-Z]{1,3}[0-9]+(?![0-9]))` +
  String.raw`(?:[A-Z]{1,8}[a-z]{2,}|[A-Z]{1,3}[0-9]+(?![0-9])|[0-9]+(?![0-9]))+)(?!${SIGN})`;
const NO_NAME = String.raw`(?<!${SIGN})(?<!\.)(?<!sha[0-9]{3}-)(?<!SHA256:)(?<!sha256=\")(?<!h1:)(?!0x|AAAA[A-Z][23]|MII[BC]IjANBg|MFkwEwYH|MHYwEAYH|MCowBQYD|${A_PATH}|${A_NAME})`;
// A row of a key that begins in another way: letters of both cases and digits all over. A shorter one counts near the header.
const LONG_ROW =
  String.raw`${NO_NAME}(?=${SIGN}{60}|(?=${SIGN}{40})${SIGN}{0,60}[+/=])(?=${SIGN}{0,60}[A-Z])(?=${SIGN}{0,60}[a-z])` +
  String.raw`(?=(?:${SIGN}{0,60}?[0-9][A-Za-z+/]){3})${SIGN}+`;
const NEAR_ROW = String.raw`${NO_NAME}(?=${SIGN}{20})(?=(?:${SIGN}{0,30}?[0-9][A-Za-z+/]){2})(?=(?:${SIGN}{0,30}?[a-z][A-Z]){2})${SIGN}+`;
// A key in groups of the same length: MIIE vQIB ADAN
const GROUP = String.raw`[A-Za-z0-9+/]`;
const GAP = String.raw`[ \t:|\-\r\n]{1,4}`;
const GROUPS =
  String.raw`(?<!${SIGN})(?=(?:${GROUP}{4}${GAP}){6}|(?:${GROUP}{5}${GAP}){6}|(?:${GROUP}{6}${GAP}){6}|(?:${GROUP}{8}${GAP}){6}|(?:${GROUP}{10}${GAP}){6})` +
  String.raw`(?=[^\r\n]{0,60}[0-9])(?=[^\r\n]{0,60}[a-z][A-Z])(?:${GROUP}{4,10}${GAP}){6,}(?:${GROUP}{1,10}(?!${SIGN}))?`;
// What can only be a part of a key, once one has begun: letters of both cases and digits, or a mix of cases that no word has.
const PART = String.raw`[A-Za-z0-9+=]`;
const KEY_PART =
  String.raw`(?<!${PART})(?!${A_NAME})(?:(?=${PART}{12})(?=${PART}{0,60}[0-9])(?=${PART}{0,60}[A-Z])(?=${PART}{0,60}[a-z])|(?=${SIGN}{12})(?=(?:${SIGN}{0,12}?[a-z][A-Z]){3})` +
  String.raw`|(?=[A-Za-z0-9+/]{2,80}==(?!${SIGN}))|(?=[^\r\n]{0,60}[0-9])(?=${SIGN}{4,24}(?:\*{2,}|\.{3,}|…|•{2,})${SIGN}{4,24})${SIGN}+[*.…•]+)${SIGN}+`;
const SHORT_PART = String.raw`(?<!${SIGN})(?=${SIGN}{0,30}[A-Za-z])(?=${SIGN}{0,30}(?:[0-9+]|[a-z][A-Z]|[A-Z]{2}[a-z]|==))${SIGN}{4,}`;
const IN_A_LINE = String.raw`(?:[^\r\n\\]|\\(?![nr]))`;
// The end of a line, a real one or one that is written out, and what stands around a row that is alone in its line.
const AROUND = String.raw`[ \t\x60'\",;)\]}|\\]{0,80}`;
const BREAK = String.raw`(?:(?:(?:\\{1,8}r)?\\{1,8}n|\\{1,8}r|(?:%0[Dd])?%0[Aa]|<br ?/?>)(?:${AROUND}\+?(?:\r\n?|\n))?|${AROUND}\+?(?:\r\n?|\n))`;
const BEFORE = String.raw`[ \t\x60'\">|]{0,40}(?:[0-9]{1,6}[:|.) \t→][ \t\x60'\">|]{0,8})?-?`;
const AFTER =
  String.raw`(?!${SIGN})(?=${AROUND}\+?(?:\\{1,8}[nr]|%0[AaDd]|<br|[\r\n]|\.\.|…|(?![\s\S])|${QUOTE}\s{0,3}[,;)\]}]` +
  String.raw`|[\[(<][ .…]{0,3}(?:[Tt]runc|TRUNC|[Cc]ut|CUT|[Rr]edact|REDACT|[Ss]nip|[Oo]mit|[0-9.…]))|-----)`;
const NO_ROW = String.raw`(?:(?:[A-Z]?[a-z]{1,15}|[A-Z]{2,15}|[0-9]+|[0-9a-f]{7,12}|[0-9a-f]{40}|[0-9a-f]{64}|${A_NAME})${AFTER}|${A_PATH})`;
// Behind the last part: a sign that is written out (\/, \u002B, %2B), the rows below that are alone in their line, and a short
// last one in the same line or in the next two.
const LAST_PART =
  String.raw`(?:(?<=${SIGN})(?:\\{1,8}(?![nrt])|%)${SIGN}+|(?<=${SIGN})${BREAK}${BEFORE}${SIGN}+${AFTER}|(?<=${SIGN})[ \t|,;_#~\x60'\"\\]{1,8}${SIGN}+${AFTER}` +
  String.raw`|(?<=${SIGN})(?:[^A-Za-z0-9+/=\r\n\\]{1,9}[0-9]{1,4})?[^A-Za-z0-9+/=\r\n\\]{1,40}${SHORT_PART})*` +
  String.raw`(?:${IN_A_LINE}{0,4000}(?:[\r\n]{1,4}|\\{1,8}[nr])${IN_A_LINE}{0,4000}${SHORT_PART}){0,2}`;
// A key that begins in no known way: its rows are glued to the header, or stand alone below it.
const ROWS_ALONE =
  String.raw`(?:${SIGN}{4,})?(?:(?<=${SIGN})${BREAK}${BEFORE}${SIGN}+${AFTER}|${BREAK}{1,4}${BEFORE}(?!${NO_ROW})${SIGN}+${AFTER}` +
  String.raw`|(?<=${SIGN}{16})[ \t|,;_#~\x60'\"\\]{1,8}(?:${SIGN}{20,}|${SIGN}+${AFTER})|${BREAK}${BEFORE}(?:Proc-Type|DEK-Info): [^\r\n\\]{0,200})*`;

// Order matters (most specific first), mirroring b12_pii_scrubber._PATTERNS. All
// regexes are global (`g`) so every occurrence is redacted; `i` mirrors the Python
// `(?i)` where present.
const PATTERNS: SecretPattern[] = [
  { label: "anthropic", re: /\bsk-ant-[A-Za-z0-9_\-]{40,}\b/g },
  { label: "openai_project", re: /\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}\b/g },
  { label: "github_pat", re: /\bgh[oprsu]_[A-Za-z0-9]{36,}\b/g },
  { label: "github_fg", re: /\bgithub_pat_[A-Za-z0-9_]{50,}\b/g },
  { label: "slack_bot", re: /\bxoxb-[0-9]{10,}-[0-9]{10,}-[A-Za-z0-9]{20,}\b/g },
  { label: "slack", re: /\b(?:xox[aeprs]|xapp)-[A-Za-z0-9\-]{20,}\b/g },
  { label: "telegram_bot", re: /\b[0-9]{8,10}:[A-Za-z0-9_\-]{35}\b/g },
  {
    label: "vendor_key",
    re: /\b(?:(?:xai|pplx)-[A-Za-z0-9]{40,}|(?:gsk|hf|npm)_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_\-]{20,})\b/g,
  },
  { label: "openai", re: /\bsk-[A-Za-z0-9]{32,}/g },
  {
    // OpenRouter, Kimi, ElevenLabs, SendGrid, Notion, Linear, DigitalOcean, webhook secrets, Google OAuth
    label: "vendor_key",
    re: new RegExp(
      String.raw`\b(?:sk-or-(?:v[0-9]-)?[A-Za-z0-9]{40,}|sk-kimi-[A-Za-z0-9_\-]{32,}|sk_[0-9a-f]{48,}|SG\.[A-Za-z0-9_\-]{16,32}\.[A-Za-z0-9_\-]{32,64}` +
        String.raw`|ntn_[A-Za-z0-9]{40,}|lin_(?:api|oauth)_[A-Za-z0-9]{32,}|do[opr]_v1_[0-9a-f]{64}|whsec_[A-Za-z0-9+/]{24,}={0,2}|GOCSPX-[A-Za-z0-9_\-]{24,})`,
      "g",
    ),
  },
  {
    label: "azure",
    re: new RegExp(
      String.raw`(?<![A-Za-z0-9_.~\-])[A-Za-z0-9_.~\-]{3}[0-9]Q~[A-Za-z0-9_.~\-]{31,34}`,
      "g",
    ),
  },
  {
    label: "discord",
    re: new RegExp(
      String.raw`(?<![A-Za-z0-9_.\-])(?=[A-Za-z0-9_.\-]{0,75}[0-9])[MNO][A-Za-z0-9_\-]{22,27}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,45}`,
      "g",
    ),
  },
  {
    label: "webhook",
    re: new RegExp(
      String.raw`https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9_\-/]{20,}` +
        String.raw`|https://(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/(?:v[0-9]{1,2}/)?webhooks/[0-9]{5,25}/[A-Za-z0-9_\-]{20,}`,
      "g",
    ),
  },
  { label: "aws_access", re: /\b(?:AKIA|ASIA)[A-Z0-9]{16}\b/g },
  // aws_secret + generic capture the secret VALUE in their LAST group; the
  // keyword/prefix is kept and only the value is redacted (see VALUE_GROUP below).
  {
    label: "aws_secret",
    re: /aws[_\-]?secret[_\-]?(?:access[_\-]?)?key\s*[=:]\s*['"]?([A-Za-z0-9/+=]{40})['"]?/gi,
  },
  { label: "bearer", re: /\bBearer\s+[A-Za-z0-9_\-.]{20,}\b/gi },
  {
    // Basic is name and password in base64: after Authorization, and elsewhere.
    label: "basic",
    re: new RegExp(
      String.raw`((?:[Aa]uthorization|AUTHORIZATION)[\x60*'\"]{0,4}\s{0,5}[:=]\s{0,5}[\x60'\"]{0,2}(?:[Bb]asic|BASIC)\s{1,5})` +
        String.raw`(?!(?:[A-Za-z]?[a-z]{1,40}|[A-Z0-9_]{1,40})(?![A-Za-z0-9+/=_\-]))([A-Za-z0-9+/_\-]{6,}={0,2})`,
      "g",
    ),
  },
  {
    label: "basic",
    re: new RegExp(
      String.raw`(\b(?:[Bb]asic|BASIC)[ \t]{1,5})(?![A-Z]?[a-z]{2,30}(?:/?[A-Z][a-z]{2,30}|/[a-z]{2,30}){0,6}[0-9]{0,4}(?![A-Za-z0-9+/=]))` +
        String.raw`(?=[A-Za-z0-9+/]{0,200}[a-z])(?=[A-Za-z0-9+/]{0,200}[A-Z])(?=[A-Za-z+/]{0,200}[0-9=])` +
        String.raw`((?:[A-Za-z0-9+/]{4}){3,}(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=|[A-Za-z0-9+/]{4})(?![A-Za-z0-9+/=_\-]))`,
      "g",
    ),
  },
  {
    // curl -u name:password
    label: "curl_user",
    re: new RegExp(
      String.raw`(\b[Cc]url\b(?:(?![Cc]url|(?:&&|[|;])\s)(?:[^\n\\]|\\\n?)){0,400}?\s(?:-[A-Za-z]{0,5}u|--user)[\s=]{0,3}\\{0,3}['\"]?(?![0-9]{1,6}:[0-9]{1,6}${STOP})[^\s:'\"\\]{0,80}:)` +
        String.raw`(?!\$[A-Za-z_({]|<[^<>\n]{1,80}>|\[REDACTED:)(${KEY_CHAR}${KEY_REST})`,
      "g",
    ),
  },
  { label: "jwt", re: /(?:(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]+|\beyJ(?=[A-Za-z0-9_\-])[A-Za-z0-9_]*(?:-(?!eyJ)[A-Za-z0-9_]*)*)\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b/g },
  { label: "google_api", re: /\bAIza[A-Za-z0-9_\-]{35}\b/g },
  { label: "stripe", re: /\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b/g },
  {
    // Finds the header; keyLength says how far the key goes. See the Python module.
    label: "pem_private_key",
    re: new RegExp(String.raw`-----BEGIN ${KIND}-----`, "g"),
  },
  {
    label: "db_uri",
    re: /\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqps?):\/\/[^:\s/@]*:[^@\s/]+@[^\s'"]+/g,
  },
  {
    // On the web a port is more common than a password. See the Python module.
    label: "db_uri",
    re: /\bhttps?:\/\/[^:\s/@]*:(?![0-9]{1,5}[,;&'"<>|?#()])[^@\s/"<>]+@[^\s'"]+/g,
  },
  {
    // A seed phrase: 12 to 24 words, also numbered or in a list.
    label: "seed_phrase",
    re: new RegExp(
      String.raw`((?:(?:seed|recovery|secret)[_\- ]?(?:phrase|words)|mnemonic(?:[_\- ]?phrase)?|kurtarma[_\- ](?:kel[iıİ]meler[iıİ]|[iıİ]fades[iıİ])[a-zıİ]{0,4}|g[iıİ]zl[iıİ][_\- ]kel[iıİ]meler[a-zıİ]{0,5})` +
        String.raw`(?:[ \t]?\([^()\n]{1,20}\))?[\x60*'\"\\]{0,9}\s{0,9}(?:[=:]|is[\s:])(?:[ \t]?[|>][+\-]?)?[\s\x60*'\"\[\\]{0,20})` +
        String.raw`(${POINT}${WORD}(?:(?:[\s,;]{1,6}|\\?${QUOTE},\s{0,6}\\?${QUOTE})${POINT}${WORD}){11,23})`,
      "gi",
    ),
  },
  {
    // The private key of a wallet.
    label: "generic",
    re: new RegExp(
      String.raw`((?:[öo]zel[_\- ]?anahtar[a-zçğıİöşü]{0,6}|pr[iıİ]vate[_\- ]?key)[\x60*'\"]{0,9}\s{0,9}(?:[=:]|is\s)?[\s\x60*'\"]{0,20})` +
        String.raw`((?:0x)?[0-9a-f]{64}(?![0-9a-z]))`,
      "gi",
    ),
  },
  {
    // A password with any characters. See the Python module for what stays.
    label: "generic",
    re: new RegExp(
      String.raw`((?:password|passwd|passphrase|parola|[şs][iıİ]fre)[a-zçğıİöşü]{0,3}${IS})(?!${NO_PASSWORD})${A_PASSWORD}`,
      "gi",
    ),
  },
  {
    // DB_PASS and pwd.
    label: "generic",
    re: new RegExp(
      String.raw`((?:(?<!render)(?<!multi)(?<!single)(?<!first)(?<!second)(?<!last)(?<!next)(?<!high)(?<!low)(?<!band)(?<!all)(?<!does)(?<!did)(?<!must)(?<!boarding)[_\-]pass` +
        String.raw`|(?<!old)pwd(?!${IS}(?:[a-z0-9ıİ_.\-]{1,30}/){1,8}[a-z0-9ıİ_.\-]{0,30}${STOP}))${IS})(?!${NO_PASSWORD}|${DATE}|(?![0-9]{1,20}${STOP})(?:${COUNT})|[~.]{0,2}/|[a-zıİ]:\\|\$[a-zıİ_][a-z0-9ıİ_]{0,60}(?:/|${STOP}))${A_PASSWORD}`,
      "gi",
    ),
  },
  {
    // client_secret, SECRET_KEY, ACCESS_TOKEN: names that end like this.
    label: "generic",
    re: new RegExp(
      String.raw`((?:(?:ap[iıİ]|access|pr[iıİ]vate|secret)[_\- ]?key|secret|${TOKEN}|g[iıİ]zl[iıİ][_\- ]?anahtar)(?!${QUOTE}{0,2}\s{0,3}(?:::|=>)|[\x60*'\"]{0,9}\s{0,40}:${ALIAS})${IS})` +
        String.raw`(?!\*{0,3}(?:${NO_KEY}))(?=${KEY_CHAR}{0,200}?[a-zıİ])(?=${KEY_PROOF})` +
        String.raw`([a-z0-9ıİ_\-.~%+/=]{8,200}(?=${NEXT_NAME})|${KEY_CHAR}{8}${KEY_REST})`,
      "gi",
    ),
  },
  {
    // DB_PASSWORD, XAI_API_KEY, api-key-prod.
    label: "generic",
    re: new RegExp(
      String.raw`((?:(?:ap[iıİ]|access|pr[iıİ]vate|secret)[_\- ]?key|password|passwd|secret|${TOKEN})` +
        String.raw`(?![a-z0-9ıİ_\-]{0,30}[_\-](?:path|f[iıİ]le|d[iıİ]r|folder|url|endpo[iıİ]nt|name|env|ref|type|model|vers[iıİ]on|at|exp[iıİ]res|exp[iıİ]ry)[\x60*'\"]*\s*[=:])(?:[_\-][a-z0-9ıİ_\-]{1,30})?` +
        String.raw`[\x60*'\"]{0,9}\s{0,40}[=:](?!${ALIAS})${IS_LONG})(?!${NO_LONG_KEY})(?=[a-zıİ_\-+=/.]{0,200}[0-9])(?=[0-9_\-+=/.]{0,200}[a-zıİ])(?=[a-z0-9ıİ_\-+=/.]{12})` +
        String.raw`([a-z0-9ıİ_\-.~%+/=]{12,200}(?=${NEXT_NAME}|\){1,3}(?:[\s.,;:]|$))|${KEY_CHAR}{12}${KEY_REST})`,
      "gi",
    ),
  },
  {
    // Leading boundary: Python's `\b` is Unicode-aware, but JS `\b` is ASCII-only
    // and would fail before the non-ASCII Turkish keyword `şifre`. Both use a lookbehind.
    //
    // Turkish i: JS `/i` folds neither `İ` (U+0130) nor `ı` (U+0131) to ASCII `i`,
    // so `ŞİFRE`, `Şıfre` or a value with one of them would slip through (Python's
    // Unicode `re.IGNORECASE` folds both). The `[iıİ]` classes on the keywords and
    // `ıİ` in the value restore that coverage.
    label: "generic",
    re: new RegExp(
      String.raw`((?<![a-z0-9_ıİçğöşü])(?:(?:ap[iıİ][_\-]?key|secret|${A_TOKEN}|g[iıİ]zl[iıİ][_\- ]?anahtar)[\x60*'\"]*\s*[=:](?!${ALIAS}|${IS_LONG}(?:${NO_LONG_KEY}))` +
        String.raw`|(?:password|passwd|parola|[şs][iıİ]fre)[\x60*'\"]*\s*[=:](?!${IS_LONG}${LONG_CALL}))[\s\x60*'\"]*)(?=[a-z0-9ıİ_\-+=/.]{12})` +
        String.raw`([a-z0-9ıİ_\-.~%+/=]{12,200}(?=${NEXT_NAME}|\){1,3}(?:[\s.,;:]|$))|${KEY_CHAR}{12}${KEY_REST})`,
      "gi",
    ),
  },
  {
    // "The password of the staging server is ...", "kullanıcı adı admin, şifresi ..."
    label: "generic",
    re: new RegExp(
      String.raw`((?<![a-z0-9_çğıİöşü])(?:(?:password|passwd|passphrase|pwd)(?:[ \t]{1,3}(?:of|for|to|on|in|at)[ \t](?:[^\n.!?]|[.!?](?!\s)){1,40}?)?[ \t]{1,3}is(?:[ \t]{1,3}now)?:?` +
        String.raw`|(?:parola|[şs][iıİ]fre)(?:s[iıİ](?:n[iıİ])?|m[iıİ]z|n[iıİ]z|y[iıİ]|m|n)?)[ \t]{1,3}[\x60*'\"(]{0,4})${LIKE_A_PASSWORD}`,
      "gi",
    ),
  },
];

// Patterns whose LAST capture group is the secret VALUE. Mirrors the Python
// `_replace`: keep everything up to the value, redact only the value (the trailing
// quote, if any, is dropped — same as Python).
const VALUE_GROUP: Record<string, number> = {
  aws_secret: 1,
  basic: 2,
  curl_user: 2,
  seed_phrase: 2,
  generic: 2,
};

function scrubDisabled(): boolean {
  const v =
    (typeof process !== "undefined" && process.env && process.env.B12_DISABLE_PII_SCRUB) || "";
  return ["1", "true", "yes"].includes(String(v).toLowerCase());
}

const [END_LINE, BEGINS, NEARBY, LONG, NEXT_PART] = [
  String.raw`-----END ${KIND}(?:-----)?`, `${FIRST_ROW}|${LONG_ROW}|${GROUPS}`, NEAR_ROW, LONG_ROW, `${KEY_PART}|${GROUPS}`,
].map((rule) => new RegExp(rule, "g"));
const [LAST, ALONE] = [LAST_PART, ROWS_ALONE].map((rule) => new RegExp(rule, "y"));

function find(re: RegExp, text: string, from = 0): { start: number; end: number } | null {
  re.lastIndex = from;
  const hit = re.exec(text);
  return hit && { start: hit.index, end: hit.index + hit[0].length };
}

/**
 * How much of the text between the header of a private key and the next header belongs to the key.
 *
 * With an END line, all up to there. A block that was cut off has none. When a key begins behind the header, all goes up
 * to its last part, with what stands between its rows. Otherwise a sentence has only named the first line of a key file,
 * and it stays. In steps, since Bun gives up one rule for all of it without a word when the text is long.
 */
function keyLength(body: string): number {
  const whole = find(END_LINE, body);
  if (whole) return whole.end;
  let first = find(BEGINS, body);
  if (!first) {
    first = find(NEARBY, body);
    if (!first || first.start > 120) return find(ALONE, body)?.end ?? 0;
  }
  let end = first.end;
  for (;;) {
    let part = find(NEXT_PART, body, end);
    if (!part || part.start - end > 1000) part = find(LONG, body, end); // only a whole row counts that far away
    if (!part) return find(LAST, body, end)?.end ?? end;
    end = part.end;
  }
}

function hidePrivateKeys(text: string, header: RegExp): string {
  let out = "";
  let done = 0;
  for (let found = find(header, text); found; found = find(header, text, found.end)) {
    const stop = text.indexOf("-----BEGIN ", found.end);
    out += text.slice(done, found.start) + "[REDACTED:pem_private_key]";
    done = found.end + keyLength(text.slice(found.end, stop >= 0 ? stop : undefined));
  }
  header.lastIndex = 0;
  return out + text.slice(done);
}

/**
 * Return `content` with known secret patterns redacted to `[REDACTED:<label>]`.
 * Honors B12_DISABLE_PII_SCRUB=1 (raw capture opt-out), exactly like the Python.
 */
export function scrubSecrets(content: string): string {
  if (!content) return content;
  if (scrubDisabled()) return content;
  let out = content;
  for (const { label, re } of PATTERNS) {
    if (label === "pem_private_key") {
      out = hidePrivateKeys(out, re);
      continue;
    }
    const valueGroup = VALUE_GROUP[label];
    out = out.replace(re, (match: string, ...rest: unknown[]) => {
      if (valueGroup) {
        const value = rest[valueGroup - 1] as string | undefined;
        if (value) {
          const vStart = match.lastIndexOf(value);
          if (vStart >= 0) return match.slice(0, vStart) + `[REDACTED:${label}]`;
        }
      }
      return `[REDACTED:${label}]`;
    });
  }
  return out;
}

/**
 * True if `content` looks credential-bearing — any secret pattern matches, or the
 * scrubber's own `[REDACTED:…]` marker is already present. Detection ignores the
 * B12_DISABLE_PII_SCRUB opt-out: the importance cap must still apply even when raw
 * capture is enabled (mirrors b12_importance.is_secret).
 */
export function isSecret(content: string): boolean {
  if (!content) return false;
  if (content.includes("[REDACTED:")) return true;
  for (const { re } of PATTERNS) {
    re.lastIndex = 0;
    const hit = re.test(content);
    re.lastIndex = 0;
    if (hit) return true;
  }
  return false;
}
