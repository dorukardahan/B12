// @bun
var __defProp = Object.defineProperty;
var __returnValue = (v) => v;
function __exportSetter(name, newValue) {
  this[name] = __returnValue.bind(null, newValue);
}
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, {
      get: all[name],
      enumerable: true,
      configurable: true,
      set: __exportSetter.bind(all, name)
    });
};

// src/index.ts
import { join as join11, basename as basename5, dirname as dirname5 } from "path";
import { existsSync as existsSync8 } from "fs";
import { homedir as homedir9 } from "os";

// src/lib/db.ts
import { createRequire } from "module";

// src/lib/search-mode.ts
function effectiveSearchMode(mode) {
  return mode === "exact" ? "exact" : "hybrid";
}

// src/lib/scrubber.ts
var IMPORTANCE_BASELINE = 0.5;
var QUOTE = String.raw`[\x60'\"]`;
var CLOSED = String.raw`(?:[\x60'\"*,;:.)}\]>]{0,6}(?:\s|$)|[,;:)}\]>]{1,4}\\{0,3}[\x60'\"{\[<]|/?>|\)[.;,)\]]` + String.raw`|[,;&]\s?[a-z\u0131\u0130_]{2,30}[=:]|\\[nrt])`;
var STOP = String.raw`(?=[;,.:)}\]>*]{0,6}(?:\s|$|\\[nrt]|\\{0,3}${QUOTE}${CLOSED}))`;
var NEXT = String.raw`\\{0,3}[\x60'\"][a-z0-9\u0131\u0130_.$ \-]{1,40}\\{0,3}[\x60'\"]\s{0,3}:`;
var CHAR = String.raw`(?:[^\s\x60'\",{]|[,{](?!${NEXT})|${QUOTE}(?!${CLOSED}))`;
var KEY_CHAR = String.raw`(?:[^\s\x60'\"\\,;{]|[,;](?!\s|$|${NEXT}|[a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{1,30}[=:])|{(?!${NEXT})` + String.raw`|\\(?!\\{0,3}${QUOTE}${CLOSED})|${QUOTE}(?!${CLOSED}))`;
var REST = String.raw`[^\s\x60'\",{]*(?:(?:[,{]+(?!${NEXT})|${QUOTE}+(?!${CLOSED}))[^\s\x60'\",{]*)*`;
var KEY_REST = String.raw`[^\s\x60'\"\\,;{]*(?:(?:[,;]+(?!\s|$|${NEXT}|[a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{1,30}[=:])|{+(?!${NEXT})` + String.raw`|\\+(?!\\{0,3}${QUOTE}${CLOSED})|${QUOTE}+(?!${CLOSED}))[^\s\x60'\"\\,;{]*)*`;
var IS = String.raw`[\x60*'\"]{0,9}\s{0,40}(?:=|:(?![\-=?+][^\s{}\x60'\"]{0,80}\}))[\s\x60'\"]{0,40}(?:\*{1,3}[\s\x60'\"]{1,20}){0,4}(?![\s\x60'\"]|\*{1,3}[\s\x60'\"])`;
var IS_LONG = String.raw`[\s\x60*'\"]{0,40}`;
var ALIAS = String.raw`[ \t]{1,9}\*[a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{0,60}(?![;,.:)}\]>]{0,5}\*)${STOP}`;
var ARGUMENT = String.raw`(?:\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[^\s()\[\]'\"]` + String.raw`|(?<=[,=+|:*/?&%<>\-])\s{1,30}(?!\s)|(?<![,=+|:*/?&%<>\-\s])\s(?=[=+|*/?&%<>:\-]))`;
var ARGUMENTS = String.raw`(?:${ARGUMENT}|\(${ARGUMENT}{0,80}\)|\[${ARGUMENT}{0,80}\]){0,200}`;
var BRACKETS = String.raw`(?:\(${ARGUMENTS}\)|\[${ARGUMENTS}\]|<(?:[a-z0-9\u0131\u0130_.,|?\[\] ]|<[a-z0-9\u0131\u0130_.,|?\[\] ]{0,60}>){0,60}>)`;
var NAME = String.raw`[a-z\u0131\u0130_]{1,40}(?:[0-9]{1,3}[a-z\u0131\u0130_]{1,40}){0,2}[0-9]{0,3}`;
var CALL = String.raw`${NAME}(?:\.${NAME}){0,5}${BRACKETS}(?:\.${NAME}|${BRACKETS}){0,5}${STOP}`;
var PARTS = String.raw`_{0,2}[a-z\u0131\u0130]{2,30}[0-9]{0,3}(?:[._]{1,2}[a-z\u0131\u0130]{1,30}(?:[0-9]{1,3}[a-z\u0131\u0130]{1,30})?[0-9]{0,3}){1,6}`;
var LONG_CALL = String.raw`${PARTS}(?:${BRACKETS}(?:\.${NAME}|${BRACKETS}){0,5}${STOP}|[(\[]\s{0,3}(?:[\r\n]|$))`;
var IN_BRACES = String.raw`(?:\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[^\s{}'\"]|(?<=[,=+|:?{])\s{1,30}(?!\s)|(?<![,=+|:?{\s])\s(?=[|=+?:}]))`;
var PLACEHOLDER = String.raw`\[REDACTED:|r?fr?['\"][^\n'\"]{0,80}\{[a-z\u0131\u0130_]|<[^<>\n\x60'\"]{1,80}>${STOP}|</[a-z\u0131\u0130]|\$\(\s?[a-z0-9\u0131\u0130_./\-]{1,60}[\s)]|\$\{{1,2}\s?[a-z\u0131\u0130_]|%\([a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{0,60}\)s` + String.raw`|[$#%@]?\{(?:${IN_BRACES}|\{${IN_BRACES}{0,60}\}){0,60}\}${STOP}`;
var DATE = String.raw`[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[t_ ][0-9]{2}:?[0-9]{2}(?::?[0-9]{2})?(?:\.[0-9]{1,9})?(?:z|[+\-][0-9]{2}:?[0-9]{2})?)?${STOP}|[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:z|am|pm)?${STOP}`;
var UNIT = String.raw`(?:[kmgbtxshd%$\u20AC\u00A3\u20BA]|[kmg]i?b|ms|sec|min|px)?`;
var COUNT = String.raw`[~+\-]?[$\u20AC\u00A3\u20BA]?[0-9][0-9.,_]{0,20}${UNIT}(?:[/:+\-][$\u20AC\u00A3\u20BA]?[0-9][0-9.,_]{0,20}${UNIT}){0,3}(?:/[a-z\u0131\u0130]{1,6}[0-9]{0,3}|\([a-z0-9\u0131\u0130]{1,6}\))?${STOP}` + String.raw`|v?[0-9]{1,4}(?:\.[0-9x]{1,4}){1,3}(?:[.+\-]?[a-z\u0131\u0130]{1,6}[.\-]?[0-9]{0,3})?${STOP}`;
var HOST = String.raw`(?:[a-z\u0131\u0130]{1,25}[0-9]{0,3}(?:-[a-z0-9\u0131\u0130]{1,15}){0,4}\.){1,5}(?:com|org|net|io|dev|ai|app|co|cloud|edu|gov|local|internal|test|example|tr|de|uk)`;
var ADDRESS = String.raw`[a-z\u0131\u0130][a-z0-9\u0131\u0130+.\-]{1,20}://|(?:[a-z0-9\u0131\u0130._+\-]{1,64}@)?${HOST}(?::[0-9]{1,5})?(?:/[^\s\x60'\"]{0,200})?${STOP}|localhost[:/]`;
var FOLDERS = String.raw`\.?[a-z\u0131\u0130]{1,30}[0-9]{0,5}(?:[._\-/]{1,2}[a-z\u0131\u0130]{1,30}[0-9]{0,5}|[._\-/][0-9]{1,5}){0,12}`;
var PATH = String.raw`[a-z\u0131\u0130]:[\\/]|/(?:etc|home|users|usr|var|run|tmp|opt|srv|mnt|app|data|dev|private|library|volumes|root|workspace|keys|secrets|config|api)/` + String.raw`|(?:~|\.{1,2})/${FOLDERS}/?(?::[0-9]{1,6})?${STOP}` + String.raw`|id_(?:rsa|dsa|ecdsa|ed25519)(?:_[a-z0-9\u0131\u0130_]{1,30})?${STOP}` + String.raw`|/?${FOLDERS}\.(?:json|ya?ml|toml|ini|conf|cfg|env|pem|key|crt|pub|p12|txt|md|csv|log|html?|py|sh|js|ts|tsx|go|rs|rb|java)(?::[0-9]{1,6})?${STOP}`;
var ELSEWHERE = String.raw`(?:process|import\.meta)\.env\b|os\.environ\b`;
var WORDS = String.raw`/?[a-z\u0131\u0130]{2,30}[0-9]{0,2}(?:[._\-/][a-z\u0131\u0130]{1,30}[0-9]{0,2}|[._\-/][0-9]{1,2}[a-z\u0131\u0130]?){1,8}/?${STOP}`;
var ACCOUNT = String.raw`\[?0x[0-9a-f]{40}(?!\.\.|\u2026|\s{1,40}[0-9a-f]{24}(?![0-9a-z]))(?:${STOP}|(?=\]\(|&[a-z\u0131\u0130_]{1,30}=))`;
var A_TOKEN = String.raw`token(?!(?:[_\-][a-z0-9\u0131\u0130_\-]{1,30})?[\x60*'\"]{0,9}\s{0,40}[=:]${IS_LONG}${ACCOUNT})`;
var TOKEN = String.raw`(?:(?:secret|pr[i\u0131\u0130]vate[_\- ]?key|ap[i\u0131\u0130][_\- ]?key)s?[a-z0-9\u0131\u0130_.\-]{0,30}(?: {1,2}[a-z0-9\u0131\u0130_.\-]{1,20}){0,2} {0,2}` + String.raw`token|${A_TOKEN})`;
var NO_LONG_KEY = String.raw`${DATE}|${ADDRESS}|${PATH}|${ELSEWHERE}|${LONG_CALL}`;
var NO_KEY = String.raw`${PLACEHOLDER}|${CALL}|${NO_LONG_KEY}|${COUNT}|${WORDS}|[$&][a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{0,60}${STOP}|%[a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{0,60}%${STOP}` + String.raw`|![a-z\u0131\u0130_]{2,30}(?:\s|$)|[a-z\u0131\u0130_.]{1,40}\)[.,;:)]|[a-z0-9\u0131\u0130_.~%+\-]{0,7}&[a-z\u0131\u0130_]{2,30}=`;
var NEXT_NAME = String.raw`[&;,][a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{1,30}[=:]|\\[nrt]`;
var NO_PASSWORD = String.raw`https?://|(?:[$&]|\*(?![^\s*]{1,80}\*))[a-z\u0131\u0130_]{1,60}(?=[;,.]{0,3}(?:[\s\x60'\"]|$))` + String.raw`|!(?:secret|vault|env|env_var|ref|sub|include|reference)\s` + String.raw`|\*{0,3}(?:${PLACEHOLDER}|${CALL})`;
var BRACKET = String.raw`(?<=[a-z\u0131\u0130])[(){}<>\[\]]{1,3}[a-z\u0131\u0130]`;
var PLAIN = String.raw`[^\s\x60'\"\\0-9!@#$%^&*+~?(){}<>\[\],;]`;
var PASSWORD_ROW = String.raw`(?:\S{0,100}?(?:pass(?:word|wd|phrase)?|pwd|parola|[\u015Fs][i\u0131\u0130]fre)[a-z\u00E7\u011F\u0131\u0130\u00F6\u015F\u00FC]{0,3}[\x60*'\"]{0,9}[=:]){3}`;
var KEY_ROW = String.raw`(?:\S{0,100}?(?:key|secret|token|anahtar)[\x60*'\"]{0,9}[=:]){3}`;
var SHOWS = String.raw`(?:[0-9]|[!@#$%^&*+~?](?:[^\s\x60'\"]|${CHAR})|${BRACKET})`;
var STEP = String.raw`(?:${PLAIN}{1,200}(?!${PLAIN})|(?!${PLAIN})${CHAR})`;
var A_PASSWORD = String.raw`(?=(?:${PLAIN}{1,60}(?!${PLAIN})|(?!${PLAIN})${CHAR}){0,16}?${SHOWS}|(?!${PASSWORD_ROW})${STEP}{0,40}?${SHOWS})(${CHAR}{6}${REST}|[^\s\x60'\"]{6,})`;
var KEY_SHOWS = String.raw`(?:[0-9]|[!@#$%^&*+~?][a-z0-9\u0131\u0130]|${BRACKET})`;
var KEY_STEP = String.raw`(?:${PLAIN}{1,60}(?!${PLAIN})|(?!${PLAIN})${KEY_CHAR})`;
var KEY_PROOF = String.raw`\*{0,3}(?!\*)(?:${KEY_STEP}{0,16}?${KEY_SHOWS}|(?!${KEY_ROW})${KEY_STEP}{0,40}?${KEY_SHOWS})`;
var LETTER = String.raw`[a-z\u00E7\u011F\u0131\u0130\u00F6\u015F\u00FC]`;
var TERM = String.raw`(?:1password|[0-9]{1,4}[a-z\u00E7\u011F\u0131\u0130\u00F6\u015F\u00FC]{4,20}|(?:sha|aes|rsa|md|base|utf|rfc|iso|hmac|pbkdf|argon|blake|hs|rs|es|ps|x|ed|curve|secp|p|cp|windows|office|oauth|web|html|css|http|ipv` + String.raw`|v|level|type|version|python|php|ubuntu|ios|cve|tls|ssl)[\-_]?[0-9]{1,5}(?:[a-z\u0131\u0130]{1,4}[0-9]?)?)(?:[\-/']${LETTER}{1,20}){0,3}[!?]{0,3}${STOP}`;
var SENTENCE_CHAR = String.raw`(?:(?![.,;:?](?:\s|$)|\)[.,;:?]{0,2}(?:\s|$)|\*{1,3}(?:[\s.,;:]|$))${CHAR})`;
var LIKE_A_PASSWORD = String.raw`(?!${PLACEHOLDER}|${TERM}|${ADDRESS}|${PATH}|/|\$[a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{0,60}${STOP}|%[0-9]|[a-z\u0131\u0130]{1,10}#[0-9]{1,6}${STOP})` + String.raw`(?=${SENTENCE_CHAR}{0,60}?${LETTER})(?=${SENTENCE_CHAR}{0,60}?[0-9])` + String.raw`(?=${SENTENCE_CHAR}{0,60}?(?:[!@#$%^&+~]|[*?](?=[a-z0-9\u0131\u0130])|[a-z\u0131\u0130][0-9]{1,20}[a-z\u0131\u0130]{1,20}[0-9])|${LETTER}{2,30}[0-9]{3}` + String.raw`|(?:${LETTER}|[0-9]){8,60}${STOP}|(?:${LETTER}|[0-9]){6}(?:-(?:${LETTER}|[0-9]){6}){2}${STOP}|(?:${LETTER}|[0-9]){6,60}(?:[\x60\"]|'(?!${LETTER})|[.,;!?)*]{0,3}(?:[\r\n]|$)|[.,;]\s))` + String.raw`(${SENTENCE_CHAR}{6}[^\s\x60'\",{.;:?)*]*(?:${SENTENCE_CHAR}[^\s\x60'\",{.;:?)*]*)*)`;
var WORD = String.raw`(?!(?:the|and|are|for|with|not|has|had|but|from|your|our|which|was|were|been|its|his|her|their|them|these|those|than|after|could|should|would` + String.raw`|some|most|many|each|every|everyone|without|within|through|unless|while|who|why|how|does|did|out|down|take|taken|made|makes|store|stored|paste` + String.raw`|nobody|user|users|uses|using|words|wallet|names)(?![a-z\u0131\u0130]))[a-z\u0131\u0130]{3,8}(?![a-z0-9\u0131\u0130]|['\"]\s{0,2}:)`;
var POINT = String.raw`(?:(?:[0-9]{1,2}[.):]?|[*+\-])\s{0,3})?`;
var KIND = String.raw`(?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?`;
var SIGN = String.raw`[A-Za-z0-9+/=]`;
var FIRST_ROW = String.raw`(?:(?:MII(?![BC]IjANBgkq)[A-P]|MI[E-H]${SIGN}(?:Ag|M[A-P])|M[A-H]${SIGN}CAQ|b3BlbnNz)[A-Za-z0-9+/=\\%]{4,}|DEK-Info: ?[A-Z0-9\-]{3,20},[0-9A-Fa-f]{4,}` + String.raw`|(?:l[Q-Za-f]${SIGN}{2}B[A-P]|xc${SIGN}{2}B[A-P]|(?:l[FHI]|x[U-X])${SIGN}E[Q-Zab])(?:(?<![A-Za-z0-9+/]{7})|(?<=\\[nr][A-Za-z0-9+/]{6})|(?=${SIGN}{0,50}[0-9+/]))[A-Za-z0-9+/=\\%]{6,})`;
var A_PATH = String.raw`(?:${SIGN}{0,60}?/)?[a-z]{3,}/`;
var A_NAME = String.raw`(?:[A-Z]{1,3}[0-9]{2,}|(?:[A-Z]{0,8}[a-z]{2,}|[A-Z]{1,3}[0-9]+(?![0-9]))` + String.raw`(?:[A-Z]{1,8}[a-z]{2,}|[A-Z]{1,3}[0-9]+(?![0-9])|[0-9]+(?![0-9]))+)(?!${SIGN})`;
var NO_NAME = String.raw`(?<!${SIGN})(?<!\.)(?<!sha[0-9]{3}-)(?<!SHA256:)(?<!sha256=\")(?<!h1:)(?!0x|AAAA[A-Z][23]|MII[BC]IjANBg|MFkwEwYH|MHYwEAYH|MCowBQYD|${A_PATH}|${A_NAME})`;
var LONG_ROW = String.raw`${NO_NAME}(?=${SIGN}{60}|(?=${SIGN}{40})${SIGN}{0,60}[+/=])(?=${SIGN}{0,60}[A-Z])(?=${SIGN}{0,60}[a-z])` + String.raw`(?=(?:${SIGN}{0,60}?[0-9][A-Za-z+/]){3})${SIGN}+`;
var NEAR_ROW = String.raw`${NO_NAME}(?=${SIGN}{20})(?=(?:${SIGN}{0,30}?[0-9][A-Za-z+/]){2})(?=(?:${SIGN}{0,30}?[a-z][A-Z]){2})${SIGN}+`;
var GROUP = String.raw`[A-Za-z0-9+/]`;
var GAP = String.raw`[ \t:|\-\r\n]{1,4}`;
var GROUPS = String.raw`(?<!${SIGN})(?=(?:${GROUP}{4}${GAP}){6}|(?:${GROUP}{5}${GAP}){6}|(?:${GROUP}{6}${GAP}){6}|(?:${GROUP}{8}${GAP}){6}|(?:${GROUP}{10}${GAP}){6})` + String.raw`(?=[^\r\n]{0,60}[0-9])(?=[^\r\n]{0,60}[a-z][A-Z])(?:${GROUP}{4,10}${GAP}){6,}(?:${GROUP}{1,10}(?!${SIGN}))?`;
var PART = String.raw`[A-Za-z0-9+=]`;
var KEY_PART = String.raw`(?<!${PART})(?!${A_NAME})(?:(?=${PART}{12})(?=${PART}{0,60}[0-9])(?=${PART}{0,60}[A-Z])(?=${PART}{0,60}[a-z])|(?=${SIGN}{12})(?=(?:${SIGN}{0,12}?[a-z][A-Z]){3})` + String.raw`|(?=[A-Za-z0-9+/]{2,80}==(?!${SIGN}))|(?=[^\r\n]{0,60}[0-9])(?=${SIGN}{4,24}(?:\*{2,}|\.{3,}|\u2026|\u2022{2,})${SIGN}{4,24})${SIGN}+[*.\u2026\u2022]+)${SIGN}+`;
var SHORT_PART = String.raw`(?<!${SIGN})(?=${SIGN}{0,30}[A-Za-z])(?=${SIGN}{0,30}(?:[0-9+]|[a-z][A-Z]|[A-Z]{2}[a-z]|==))${SIGN}{4,}`;
var IN_A_LINE = String.raw`(?:[^\r\n\\]|\\(?![nr]))`;
var AROUND = String.raw`[ \t\x60'\",;)\]}|\\]{0,80}`;
var BREAK = String.raw`(?:(?:(?:\\{1,8}r)?\\{1,8}n|\\{1,8}r|(?:%0[Dd])?%0[Aa]|<br ?/?>)(?:${AROUND}\+?(?:\r\n?|\n))?|${AROUND}\+?(?:\r\n?|\n))`;
var BEFORE = String.raw`[ \t\x60'\">|]{0,40}(?:[0-9]{1,6}[:|.) \t\u2192][ \t\x60'\">|]{0,8})?-?`;
var AFTER = String.raw`(?!${SIGN})(?=${AROUND}\+?(?:\\{1,8}[nr]|%0[AaDd]|<br|[\r\n]|\.\.|\u2026|(?![\s\S])|${QUOTE}\s{0,3}[,;)\]}]` + String.raw`|[\[(<][ .\u2026]{0,3}(?:[Tt]runc|TRUNC|[Cc]ut|CUT|[Rr]edact|REDACT|[Ss]nip|[Oo]mit|[0-9.\u2026]))|-----)`;
var NO_ROW = String.raw`(?:(?:[A-Z]?[a-z]{1,15}|[A-Z]{2,15}|[0-9]+|[0-9a-f]{7,12}|[0-9a-f]{40}|[0-9a-f]{64}|${A_NAME})${AFTER}|${A_PATH})`;
var LAST_PART = String.raw`(?:(?<=${SIGN})(?:\\{1,8}(?![nrt])|%)${SIGN}+|(?<=${SIGN})${BREAK}${BEFORE}${SIGN}+${AFTER}|(?<=${SIGN})[ \t|,;_#~\x60'\"\\]{1,8}${SIGN}+${AFTER}` + String.raw`|(?<=${SIGN})(?:[^A-Za-z0-9+/=\r\n\\]{1,9}[0-9]{1,4})?[^A-Za-z0-9+/=\r\n\\]{1,40}${SHORT_PART})*` + String.raw`(?:${IN_A_LINE}{0,4000}(?:[\r\n]{1,4}|\\{1,8}[nr])${IN_A_LINE}{0,4000}${SHORT_PART}){0,2}`;
var ROWS_ALONE = String.raw`(?:${SIGN}{4,})?(?:(?<=${SIGN})${BREAK}${BEFORE}${SIGN}+${AFTER}|${BREAK}{1,4}${BEFORE}(?!${NO_ROW})${SIGN}+${AFTER}` + String.raw`|(?<=${SIGN}{16})[ \t|,;_#~\x60'\"\\]{1,8}(?:${SIGN}{20,}|${SIGN}+${AFTER})|${BREAK}${BEFORE}(?:Proc-Type|DEK-Info): [^\r\n\\]{0,200})*`;
var PATTERNS = [
  { label: "anthropic", re: /\bsk-ant-[A-Za-z0-9_\-]{40,}\b/g },
  { label: "openai_project", re: /\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}\b/g },
  { label: "github_pat", re: /\bgh[oprsu]_[A-Za-z0-9]{36,}\b/g },
  { label: "github_fg", re: /\bgithub_pat_[A-Za-z0-9_]{50,}\b/g },
  { label: "slack_bot", re: /\bxoxb-[0-9]{10,}-[0-9]{10,}-[A-Za-z0-9]{20,}\b/g },
  { label: "slack", re: /\b(?:xox[aeprs]|xapp)-[A-Za-z0-9\-]{20,}\b/g },
  { label: "telegram_bot", re: /\b[0-9]{8,10}:[A-Za-z0-9_\-]{35}\b/g },
  {
    label: "vendor_key",
    re: /\b(?:(?:xai|pplx)-[A-Za-z0-9]{40,}|(?:gsk|hf|npm)_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_\-]{20,})\b/g
  },
  { label: "openai", re: /\bsk-[A-Za-z0-9]{32,}/g },
  {
    label: "vendor_key",
    re: new RegExp(String.raw`\b(?:sk-or-(?:v[0-9]-)?[A-Za-z0-9]{40,}|sk-kimi-[A-Za-z0-9_\-]{32,}|sk_[0-9a-f]{48,}|SG\.[A-Za-z0-9_\-]{16,32}\.[A-Za-z0-9_\-]{32,64}` + String.raw`|ntn_[A-Za-z0-9]{40,}|lin_(?:api|oauth)_[A-Za-z0-9]{32,}|do[opr]_v1_[0-9a-f]{64}|whsec_[A-Za-z0-9+/]{24,}={0,2}|GOCSPX-[A-Za-z0-9_\-]{24,})`, "g")
  },
  {
    label: "azure",
    re: new RegExp(String.raw`(?<![A-Za-z0-9_.~\-])[A-Za-z0-9_.~\-]{3}[0-9]Q~[A-Za-z0-9_.~\-]{31,34}`, "g")
  },
  {
    label: "discord",
    re: new RegExp(String.raw`(?<![A-Za-z0-9_.\-])(?=[A-Za-z0-9_.\-]{0,75}[0-9])[MNO][A-Za-z0-9_\-]{22,27}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,45}`, "g")
  },
  {
    label: "webhook",
    re: new RegExp(String.raw`https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9_\-/]{20,}` + String.raw`|https://(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/(?:v[0-9]{1,2}/)?webhooks/[0-9]{5,25}/[A-Za-z0-9_\-]{20,}`, "g")
  },
  { label: "aws_access", re: /\b(?:AKIA|ASIA)[A-Z0-9]{16}\b/g },
  {
    label: "aws_secret",
    re: /aws[_\-]?secret[_\-]?(?:access[_\-]?)?key\s*[=:]\s*['"]?([A-Za-z0-9/+=]{40})['"]?/gi
  },
  { label: "bearer", re: /\bBearer\s+[A-Za-z0-9_\-.]{20,}\b/gi },
  {
    label: "basic",
    re: new RegExp(String.raw`((?:[Aa]uthorization|AUTHORIZATION)[\x60*'\"]{0,4}\s{0,5}[:=]\s{0,5}[\x60'\"]{0,2}(?:[Bb]asic|BASIC)\s{1,5})` + String.raw`(?!(?:[A-Za-z]?[a-z]{1,40}|[A-Z0-9_]{1,40})(?![A-Za-z0-9+/=_\-]))([A-Za-z0-9+/_\-]{6,}={0,2})`, "g")
  },
  {
    label: "basic",
    re: new RegExp(String.raw`(\b(?:[Bb]asic|BASIC)[ \t]{1,5})(?![A-Z]?[a-z]{2,30}(?:/?[A-Z][a-z]{2,30}|/[a-z]{2,30}){0,6}[0-9]{0,4}(?![A-Za-z0-9+/=]))` + String.raw`(?=[A-Za-z0-9+/]{0,200}[a-z])(?=[A-Za-z0-9+/]{0,200}[A-Z])(?=[A-Za-z+/]{0,200}[0-9=])` + String.raw`((?:[A-Za-z0-9+/]{4}){3,}(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=|[A-Za-z0-9+/]{4})(?![A-Za-z0-9+/=_\-]))`, "g")
  },
  {
    label: "curl_user",
    re: new RegExp(String.raw`(\b[Cc]url\b(?:(?![Cc]url|(?:&&|[|;])\s)(?:[^\n\\]|\\\n?)){0,400}?\s(?:-[A-Za-z]{0,5}u|--user)[\s=]{0,3}\\{0,3}['\"]?(?![0-9]{1,6}:[0-9]{1,6}${STOP})[^\s:'\"\\]{0,80}:)` + String.raw`(?!\$[A-Za-z_({]|<[^<>\n]{1,80}>|\[REDACTED:)(${KEY_CHAR}${KEY_REST})`, "g")
  },
  { label: "jwt", re: /(?:(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]+|\beyJ(?=[A-Za-z0-9_\-])[A-Za-z0-9_]*(?:-(?!eyJ)[A-Za-z0-9_]*)*)\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b/g },
  { label: "google_api", re: /\bAIza[A-Za-z0-9_\-]{35}\b/g },
  { label: "stripe", re: /\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b/g },
  {
    label: "pem_private_key",
    re: new RegExp(String.raw`-----BEGIN ${KIND}-----`, "g")
  },
  {
    label: "db_uri",
    re: /\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqps?):\/\/[^:\s/@]*:[^@\s/]+@[^\s'"]+/g
  },
  {
    label: "db_uri",
    re: /\bhttps?:\/\/[^:\s/@]*:(?![0-9]{1,5}[,;&'"<>|?#()])[^@\s/"<>]+@[^\s'"]+/g
  },
  {
    label: "seed_phrase",
    re: new RegExp(String.raw`((?:(?:seed|recovery|secret)[_\- ]?(?:phrase|words)|mnemonic(?:[_\- ]?phrase)?|kurtarma[_\- ](?:kel[i\u0131\u0130]meler[i\u0131\u0130]|[i\u0131\u0130]fades[i\u0131\u0130])[a-z\u0131\u0130]{0,4}|g[i\u0131\u0130]zl[i\u0131\u0130][_\- ]kel[i\u0131\u0130]meler[a-z\u0131\u0130]{0,5})` + String.raw`(?:[ \t]?\([^()\n]{1,20}\))?[\x60*'\"\\]{0,9}\s{0,9}(?:[=:]|is[\s:])(?:[ \t]?[|>][+\-]?)?[\s\x60*'\"\[\\]{0,20})` + String.raw`(${POINT}${WORD}(?:(?:[\s,;]{1,6}|\\?${QUOTE},\s{0,6}\\?${QUOTE})${POINT}${WORD}){11,23})`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?:[\u00F6o]zel[_\- ]?anahtar[a-z\u00E7\u011F\u0131\u0130\u00F6\u015F\u00FC]{0,6}|pr[i\u0131\u0130]vate[_\- ]?key)[\x60*'\"]{0,9}\s{0,9}(?:[=:]|is\s)?[\s\x60*'\"]{0,20})` + String.raw`((?:0x)?[0-9a-f]{64}(?![0-9a-z]))`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?:password|passwd|passphrase|parola|[\u015Fs][i\u0131\u0130]fre)[a-z\u00E7\u011F\u0131\u0130\u00F6\u015F\u00FC]{0,3}${IS})(?!${NO_PASSWORD})${A_PASSWORD}`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?:(?<!render)(?<!multi)(?<!single)(?<!first)(?<!second)(?<!last)(?<!next)(?<!high)(?<!low)(?<!band)(?<!all)(?<!does)(?<!did)(?<!must)(?<!boarding)[_\-]pass` + String.raw`|(?<!old)pwd(?!${IS}(?:[a-z0-9\u0131\u0130_.\-]{1,30}/){1,8}[a-z0-9\u0131\u0130_.\-]{0,30}${STOP}))${IS})(?!${NO_PASSWORD}|${DATE}|(?![0-9]{1,20}${STOP})(?:${COUNT})|[~.]{0,2}/|[a-z\u0131\u0130]:\\|\$[a-z\u0131\u0130_][a-z0-9\u0131\u0130_]{0,60}(?:/|${STOP}))${A_PASSWORD}`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?:(?:ap[i\u0131\u0130]|access|pr[i\u0131\u0130]vate|secret)[_\- ]?key|secret|${TOKEN}|g[i\u0131\u0130]zl[i\u0131\u0130][_\- ]?anahtar)(?!${QUOTE}{0,2}\s{0,3}(?:::|=>)|[\x60*'\"]{0,9}\s{0,40}:${ALIAS})${IS})` + String.raw`(?!\*{0,3}(?:${NO_KEY}))(?=${KEY_CHAR}{0,200}?[a-z\u0131\u0130])(?=${KEY_PROOF})` + String.raw`([a-z0-9\u0131\u0130_\-.~%+/=]{8,200}(?=${NEXT_NAME})|${KEY_CHAR}{8}${KEY_REST})`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?:(?:ap[i\u0131\u0130]|access|pr[i\u0131\u0130]vate|secret)[_\- ]?key|password|passwd|secret|${TOKEN})` + String.raw`(?![a-z0-9\u0131\u0130_\-]{0,30}[_\-](?:path|f[i\u0131\u0130]le|d[i\u0131\u0130]r|folder|url|endpo[i\u0131\u0130]nt|name|env|ref|type|model|vers[i\u0131\u0130]on|at|exp[i\u0131\u0130]res|exp[i\u0131\u0130]ry)[\x60*'\"]*\s*[=:])(?:[_\-][a-z0-9\u0131\u0130_\-]{1,30})?` + String.raw`[\x60*'\"]{0,9}\s{0,40}[=:](?!${ALIAS})${IS_LONG})(?!${NO_LONG_KEY})(?=[a-z\u0131\u0130_\-+=/.]{0,200}[0-9])(?=[0-9_\-+=/.]{0,200}[a-z\u0131\u0130])(?=[a-z0-9\u0131\u0130_\-+=/.]{12})` + String.raw`([a-z0-9\u0131\u0130_\-.~%+/=]{12,200}(?=${NEXT_NAME}|\){1,3}(?:[\s.,;:]|$))|${KEY_CHAR}{12}${KEY_REST})`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?<![a-z0-9_\u0131\u0130\u00E7\u011F\u00F6\u015F\u00FC])(?:(?:ap[i\u0131\u0130][_\-]?key|secret|${A_TOKEN}|g[i\u0131\u0130]zl[i\u0131\u0130][_\- ]?anahtar)[\x60*'\"]*\s*[=:](?!${ALIAS}|${IS_LONG}(?:${NO_LONG_KEY}))` + String.raw`|(?:password|passwd|parola|[\u015Fs][i\u0131\u0130]fre)[\x60*'\"]*\s*[=:](?!${IS_LONG}${LONG_CALL}))[\s\x60*'\"]*)(?=[a-z0-9\u0131\u0130_\-+=/.]{12})` + String.raw`([a-z0-9\u0131\u0130_\-.~%+/=]{12,200}(?=${NEXT_NAME}|\){1,3}(?:[\s.,;:]|$))|${KEY_CHAR}{12}${KEY_REST})`, "gi")
  },
  {
    label: "generic",
    re: new RegExp(String.raw`((?<![a-z0-9_\u00E7\u011F\u0131\u0130\u00F6\u015F\u00FC])(?:(?:password|passwd|passphrase|pwd)(?:[ \t]{1,3}(?:of|for|to|on|in|at)[ \t](?:[^\n.!?]|[.!?](?!\s)){1,40}?)?[ \t]{1,3}is(?:[ \t]{1,3}now)?:?` + String.raw`|(?:parola|[\u015Fs][i\u0131\u0130]fre)(?:s[i\u0131\u0130](?:n[i\u0131\u0130])?|m[i\u0131\u0130]z|n[i\u0131\u0130]z|y[i\u0131\u0130]|m|n)?)[ \t]{1,3}[\x60*'\"(]{0,4})${LIKE_A_PASSWORD}`, "gi")
  }
];
var VALUE_GROUP = {
  aws_secret: 1,
  basic: 2,
  curl_user: 2,
  seed_phrase: 2,
  generic: 2
};
function scrubDisabled() {
  const v = typeof process !== "undefined" && process.env && process.env.B12_DISABLE_PII_SCRUB || "";
  return ["1", "true", "yes"].includes(String(v).toLowerCase());
}
var [END_LINE, BEGINS, NEARBY, LONG, NEXT_PART] = [
  String.raw`-----END ${KIND}(?:-----)?`,
  `${FIRST_ROW}|${LONG_ROW}|${GROUPS}`,
  NEAR_ROW,
  LONG_ROW,
  `${KEY_PART}|${GROUPS}`
].map((rule) => new RegExp(rule, "g"));
var [LAST, ALONE] = [LAST_PART, ROWS_ALONE].map((rule) => new RegExp(rule, "y"));
function find(re, text, from = 0) {
  re.lastIndex = from;
  const hit = re.exec(text);
  return hit && { start: hit.index, end: hit.index + hit[0].length };
}
function keyLength(body) {
  const whole = find(END_LINE, body);
  if (whole)
    return whole.end;
  let first = find(BEGINS, body);
  if (!first) {
    first = find(NEARBY, body);
    if (!first || first.start > 120)
      return find(ALONE, body)?.end ?? 0;
  }
  let end = first.end;
  for (;; ) {
    let part = find(NEXT_PART, body, end);
    if (!part || part.start - end > 1000)
      part = find(LONG, body, end);
    if (!part)
      return find(LAST, body, end)?.end ?? end;
    end = part.end;
  }
}
function hidePrivateKeys(text, header) {
  let out = "";
  let done = 0;
  for (let found = find(header, text);found; found = find(header, text, found.end)) {
    const stop = text.indexOf("-----BEGIN ", found.end);
    out += text.slice(done, found.start) + "[REDACTED:pem_private_key]";
    done = found.end + keyLength(text.slice(found.end, stop >= 0 ? stop : undefined));
  }
  header.lastIndex = 0;
  return out + text.slice(done);
}
function scrubSecrets(content) {
  if (!content)
    return content;
  if (scrubDisabled())
    return content;
  let out = content;
  for (const { label, re } of PATTERNS) {
    if (label === "pem_private_key") {
      out = hidePrivateKeys(out, re);
      continue;
    }
    const valueGroup = VALUE_GROUP[label];
    out = out.replace(re, (match, ...rest) => {
      if (valueGroup) {
        const value = rest[valueGroup - 1];
        if (value) {
          const vStart = match.lastIndexOf(value);
          if (vStart >= 0)
            return match.slice(0, vStart) + `[REDACTED:${label}]`;
        }
      }
      return `[REDACTED:${label}]`;
    });
  }
  return out;
}
function isSecret(content) {
  if (!content)
    return false;
  if (content.includes("[REDACTED:"))
    return true;
  for (const { re } of PATTERNS) {
    re.lastIndex = 0;
    const hit = re.test(content);
    re.lastIndex = 0;
    if (hit)
      return true;
  }
  return false;
}

// src/lib/db.ts
import { createHash } from "crypto";
import { homedir } from "os";
import { dirname, join } from "path";
import { platform } from "process";
import { readFileSync, existsSync, mkdirSync, appendFileSync } from "fs";
var BUSY_TIMEOUT_MS = 1000;
function isBusy(err) {
  return /database is locked|SQLITE_BUSY/.test(String(err));
}
function isRefusedAsForgotten(err) {
  return String(err).includes("memory_forget was told to forget this session");
}
function openSqlite(path) {
  const require2 = createRequire(import.meta.url);
  if (process.versions.bun)
    return new (require2("bun:sqlite")).Database(path);
  return new (require2("node:sqlite")).DatabaseSync(path, { enableForeignKeyConstraints: false });
}
function getDbPath() {
  const home = homedir();
  if (platform === "darwin") {
    return join(home, "Library", "Application Support", "mcp-memory", "sqlite_vec.db");
  }
  if (platform === "win32") {
    return join(home, "AppData", "Local", "mcp-memory", "sqlite_vec.db");
  }
  return join(home, ".local", "share", "mcp-memory", "sqlite_vec.db");
}
function sessionForgotten(storePath, sessionId) {
  try {
    return readFileSync(join(dirname(storePath), "forgotten-sessions"), "utf-8").split(/\s+/).some((known) => known === sessionId || known.length === 12 && known === sessionId.slice(0, 12));
  } catch {
    return false;
  }
}
function computeContentHash(content) {
  return createHash("sha256").update(content.trim().toLowerCase()).digest("hex");
}
function normalizeTags(tags) {
  if (tags == null)
    return "";
  if (Array.isArray(tags))
    return tags.filter((t) => t).join(",");
  return String(tags);
}
function escapeLike(value) {
  return value.replace(/\\/g, "\\\\").replace(/%/g, "\\%").replace(/_/g, "\\_");
}
function tagPredicate(column) {
  const normalized = `replace(replace(COALESCE(${column}, ''), ', ', ','), ' ,', ',')`;
  return `(',' || ${normalized} || ',') LIKE ? ESCAPE '\\'`;
}
function tagParam(tag) {
  return `%,${escapeLike(tag.trim())},%`;
}
function nowTs() {
  const ts = Math.floor(Date.now() / 1000);
  const iso = new Date(ts * 1000).toISOString();
  return [ts, iso];
}
function isExpiredValidUntil(value) {
  if (!value)
    return false;
  const ts = Date.parse(value);
  return !Number.isNaN(ts) && ts <= Date.now();
}
function activeValidUntilPredicate(column = "valid_until") {
  return `(${column} IS NULL OR datetime(${column}) > datetime('now'))`;
}
function validateMetadata(value) {
  if (value == null)
    return "{}";
  if (typeof value === "object")
    return JSON.stringify(value);
  if (typeof value === "string") {
    const s = value.trim();
    if (!s)
      return "{}";
    try {
      JSON.parse(s);
      return s;
    } catch {
      return "{}";
    }
  }
  try {
    return JSON.stringify(value);
  } catch {
    return "{}";
  }
}
function numEnv(name, dflt) {
  const v = Number(process.env[name] ?? dflt);
  return Number.isFinite(v) ? v : dflt;
}
var AGING_ALPHA = numEnv("B12_AGING_ALPHA", 4);
var WEIGHTS = {
  decay: numEnv("B12_WEIGHT_DECAY", 0.25),
  importance: numEnv("B12_WEIGHT_IMPORTANCE", 0.25),
  relevance: numEnv("B12_WEIGHT_RELEVANCE", 0.4),
  strength: numEnv("B12_WEIGHT_STRENGTH", 0.1)
};
function unifiedScore(row, relevance) {
  const nowTs2 = Math.floor(Date.now() / 1000);
  const accessed = row.last_accessed_at ?? row.created_at ?? nowTs2;
  const ageDays = Math.max((nowTs2 - accessed) / 86400, 0.001);
  let strength = row.strength ?? 1;
  if (strength <= 0)
    strength = 0.01;
  let meta = {};
  try {
    meta = JSON.parse(row.metadata || "{}");
  } catch {}
  const rawImportance = meta.importance_score;
  const raw = typeof rawImportance === "number" && Number.isFinite(rawImportance) ? rawImportance : 0.5;
  const importance = Math.max(0, Math.min(raw >= 1 ? raw / 2 : raw, 1));
  const effStability = strength * (1 + AGING_ALPHA * importance);
  const decay = Math.max(1 / (1 + ageDays / (9 * effStability)), 0.01);
  const strengthScore = Math.min(strength / 5, 1);
  return WEIGHTS.decay * decay + WEIGHTS.importance * importance + WEIGHTS.relevance * relevance + WEIGHTS.strength * strengthScore;
}
function showMemory(row) {
  const line = row.content.replace(/\s+/g, " ").trim();
  const text = line.length <= 500 ? line : line.slice(0, 500).replace(/ \S*$/, "") + " \u2026";
  return text.startsWith("[") ? text : `[${row.memory_type || "general"}] ${text}`;
}
function formatMemory(row, score) {
  const parts = [
    `[${row.memory_type || "general"}] ${row.content.slice(0, 500)}`
  ];
  if (row.tags)
    parts.push(`  Tags: ${row.tags}`);
  parts.push(`  Hash: ${row.content_hash}  Created: ${row.created_at_iso || "?"}`);
  if (score !== undefined)
    parts.push(`  Score: ${score.toFixed(3)}`);
  return parts.join(`
`);
}

class B12Database {
  db;
  path;
  constructor(dbPath) {
    this.path = dbPath || getDbPath();
    const dir = join(this.path, "..");
    if (!existsSync(dir))
      mkdirSync(dir, { recursive: true });
    this.db = openSqlite(this.path);
    this.db.exec(`PRAGMA busy_timeout = ${BUSY_TIMEOUT_MS}`);
    this.db.exec("PRAGMA journal_mode = WAL");
    this.db.exec("PRAGMA wal_autocheckpoint = 100");
  }
  close() {
    this.db.close();
  }
  get raw() {
    return this.db;
  }
  store(options) {
    return this.transaction(() => this.storeLocked(options));
  }
  transaction(work) {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const result = work();
      this.db.exec("COMMIT");
      return result;
    } catch (err) {
      try {
        this.db.exec("ROLLBACK");
      } catch {}
      throw err;
    }
  }
  storeLocked(options) {
    const { valid_until } = options;
    const secret = isSecret(options.content);
    const content = scrubSecrets(options.content);
    const tags = normalizeTags(options.tags);
    const requestedMemoryType = options.memory_type;
    const memoryType = requestedMemoryType || "general";
    const contentHash = computeContentHash(content);
    const [ts, iso] = nowTs();
    const defaultMeta = {
      quality_score: 0.5,
      quality_provider: "implicit",
      access_count: 0,
      source_type: "user",
      credibility: 1
    };
    const explicitMeta = { ...options.metadata || {} };
    if (secret)
      explicitMeta.importance_score = IMPORTANCE_BASELINE;
    const metaJson = validateMetadata({ ...defaultMeta, ...explicitMeta });
    const existing = this.db.prepare("SELECT id, deleted_at, tags, metadata, valid_until FROM memories WHERE content_hash = ?").get(contentHash);
    if (existing && options.keepExisting) {
      return { hash: contentHash, id: existing.id, existed: true };
    }
    if (existing && existing.deleted_at !== null) {
      this.db.prepare(`UPDATE memories SET deleted_at = NULL, strength = 1.0,
           tags = ?, memory_type = ?, metadata = ?,
           updated_at = ?, updated_at_iso = ?, valid_until = ?
           WHERE content_hash = ?`).run(tags, memoryType, metaJson, ts, iso, valid_until ?? null, contentHash);
    } else if (existing) {
      const mergedTags = normalizeTags(Array.from(new Set([
        ...normalizeTags(existing.tags).split(","),
        ...tags.split(",")
      ])));
      let existingMeta = {};
      try {
        existingMeta = existing.metadata ? JSON.parse(existing.metadata) : {};
      } catch {}
      const mergedMeta = validateMetadata({ ...defaultMeta, ...existingMeta, ...explicitMeta });
      const nextValidUntil = valid_until !== undefined ? valid_until : isExpiredValidUntil(existing.valid_until) ? null : existing.valid_until ?? null;
      this.db.prepare(`UPDATE memories SET tags = ?, metadata = ?,
           memory_type = COALESCE(?, memory_type),
           updated_at = ?, updated_at_iso = ?, valid_until = ?
           WHERE content_hash = ?`).run(mergedTags, mergedMeta, requestedMemoryType ?? null, ts, iso, nextValidUntil, contentHash);
    } else {
      this.db.prepare(`INSERT OR IGNORE INTO memories
           (content_hash, content, tags, memory_type, metadata,
            strength, created_at, created_at_iso, updated_at, updated_at_iso,
            valid_until)
           VALUES (?, ?, ?, ?, ?, 1.0, ?, ?, ?, ?, ?)`).run(contentHash, content, tags, memoryType, metaJson, ts, iso, ts, iso, valid_until ?? null);
    }
    const row = this.db.prepare("SELECT id FROM memories WHERE content_hash = ?").get(contentHash);
    if (!row) {
      throw new Error("memory store failed: row was not created");
    }
    if (row && options.embedding)
      this.storeEmbedding(row.id, options.embedding);
    return { hash: contentHash, id: row.id };
  }
  storeEmbedding(memoryId, embedding) {
    const blob = typeof embedding === "string" ? Buffer.from(embedding, "base64") : embedding;
    try {
      const exists = this.db.prepare("SELECT 1 FROM memory_embeddings WHERE rowid = ? LIMIT 1").get(memoryId);
      if (exists) {
        this.db.prepare("UPDATE memory_embeddings SET content_embedding = ? WHERE rowid = ?").run(blob, memoryId);
      } else {
        this.db.prepare("INSERT INTO memory_embeddings (rowid, content_embedding) VALUES (?, ?)").run(memoryId, blob);
      }
    } catch {}
  }
  search(options = {}) {
    const {
      query = "",
      mode = "hybrid",
      limit = 10,
      stemmed = false,
      maxResponseChars = 40000
    } = options;
    const boost = options.boost ?? true;
    const tagList = normalizeTags(options.tags).split(",").map((t) => t.trim()).filter(Boolean);
    const wheres = [
      "m.deleted_at IS NULL",
      activeValidUntilPredicate("m.valid_until")
    ];
    const params = [];
    for (const t of tagList) {
      wheres.push(tagPredicate("m.tags"));
      params.push(tagParam(t));
    }
    if (options.after) {
      const ts = Math.floor(new Date(options.after).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at >= ?");
        params.push(ts);
      }
    }
    if (options.before) {
      const ts = Math.floor(new Date(options.before).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at <= ?");
        params.push(ts);
      }
    }
    const whereSql = wheres.join(" AND ");
    const results = new Map;
    const searchMode = effectiveSearchMode(mode);
    if (searchMode === "exact" && query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE m.content LIKE ? ESCAPE '\\' AND ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(`%${escapeLike(query)}%`, ...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: unifiedScore(r, 0.9) });
      }
    }
    if (searchMode === "hybrid" && query) {
      const ftsTable = stemmed ? "memory_fts_stemmed" : "memory_content_fts";
      for (const ftsAttempt of ["phrase", "or"]) {
        try {
          let ftsQuery;
          if (ftsAttempt === "phrase") {
            ftsQuery = '"' + query.replace(/"/g, '""') + '"';
          } else {
            const words = query.split(/\s+/).map((w) => w.trim()).filter((w) => w.length >= (stemmed ? 2 : 3));
            if (!words.length)
              break;
            ftsQuery = words.map((w) => '"' + w.replace(/"/g, '""') + '"').join(" OR ");
          }
          const ftsRows = this.db.prepare(`SELECT m.*, rank
               FROM ${ftsTable} fts
               JOIN memories m ON m.id = fts.rowid
               WHERE fts.content MATCH ? AND ${whereSql}
               ORDER BY rank LIMIT ?`).all(ftsQuery, ...params, limit);
          for (const r of ftsRows) {
            const bonus = ftsAttempt === "phrase" ? 0.1 : 0;
            const rawRelevance = Math.min(Math.abs(r.rank) / 20, 1) + bonus;
            const score = unifiedScore(r, rawRelevance);
            const existing = results.get(r.content_hash);
            if (!existing || existing.score < score) {
              results.set(r.content_hash, { row: r, score });
            }
          }
        } catch {
          continue;
        }
      }
    }
    if (!query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: 0.5 });
      }
    }
    const sorted = [...results.values()].sort((a, b) => b.score - a.score).slice(0, limit);
    if (boost && query && sorted.length > 0) {
      this.boostStrength(sorted.map((s) => s.row.id));
    }
    return sorted.map(({ row, score }) => ({
      id: row.id,
      display: showMemory(row),
      score
    }));
  }
  searchFormatted(options = {}) {
    const { limit = 10, maxResponseChars = 40000 } = options;
    const boost = options.boost ?? true;
    const tagList = normalizeTags(options.tags).split(",").map((t) => t.trim()).filter(Boolean);
    const wheres = [
      "m.deleted_at IS NULL",
      activeValidUntilPredicate("m.valid_until")
    ];
    const params = [];
    for (const t of tagList) {
      wheres.push(tagPredicate("m.tags"));
      params.push(tagParam(t));
    }
    if (options.after) {
      const ts = Math.floor(new Date(options.after).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at >= ?");
        params.push(ts);
      }
    }
    if (options.before) {
      const ts = Math.floor(new Date(options.before).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at <= ?");
        params.push(ts);
      }
    }
    const whereSql = wheres.join(" AND ");
    const results = new Map;
    const query = options.query || "";
    const mode = effectiveSearchMode(options.mode || "hybrid");
    const stemmed = options.stemmed ?? false;
    if (mode === "exact" && query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE m.content LIKE ? ESCAPE '\\' AND ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(`%${escapeLike(query)}%`, ...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: unifiedScore(r, 0.9) });
      }
    }
    if (mode === "hybrid" && query) {
      const ftsTable = stemmed ? "memory_fts_stemmed" : "memory_content_fts";
      for (const ftsAttempt of ["phrase", "or"]) {
        try {
          let ftsQuery;
          if (ftsAttempt === "phrase") {
            ftsQuery = '"' + query.replace(/"/g, '""') + '"';
          } else {
            const words = query.split(/\s+/).map((w) => w.trim()).filter((w) => w.length >= (stemmed ? 2 : 3));
            if (!words.length)
              break;
            ftsQuery = words.map((w) => '"' + w.replace(/"/g, '""') + '"').join(" OR ");
          }
          const ftsRows = this.db.prepare(`SELECT m.*, rank
               FROM ${ftsTable} fts
               JOIN memories m ON m.id = fts.rowid
               WHERE fts.content MATCH ? AND ${whereSql}
               ORDER BY rank LIMIT ?`).all(ftsQuery, ...params, limit);
          for (const r of ftsRows) {
            const bonus = ftsAttempt === "phrase" ? 0.1 : 0;
            const rawRel = Math.min(Math.abs(r.rank) / 20, 1) + bonus;
            const score = unifiedScore(r, rawRel);
            const existing = results.get(r.content_hash);
            if (!existing || existing.score < score) {
              results.set(r.content_hash, { row: r, score });
            }
          }
        } catch {
          continue;
        }
      }
    }
    if (!query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: 0.5 });
      }
    }
    const sorted = [...results.values()].sort((a, b) => b.score - a.score).slice(0, limit);
    if (boost && query && sorted.length > 0) {
      this.boostStrength(sorted.map((s) => s.row.id));
    }
    if (!sorted.length)
      return "No memories found.";
    const outputParts = [`Found ${sorted.length} memories:
`];
    let totalChars = 0;
    for (const { row, score } of sorted) {
      const entry = formatMemory(row, score) + `
`;
      if (totalChars + entry.length > maxResponseChars) {
        outputParts.push(`
... truncated (${sorted.length} total)`);
        break;
      }
      outputParts.push(entry);
      totalChars += entry.length;
    }
    return outputParts.join(`
`);
  }
  getByTags(tags, limit = 10) {
    const tagList = normalizeTags(tags).split(",").map((t) => t.trim()).filter(Boolean);
    if (!tagList.length)
      return [];
    const wheres = [
      "deleted_at IS NULL",
      activeValidUntilPredicate("valid_until")
    ];
    const params = [];
    for (const t of tagList) {
      wheres.push(tagPredicate("tags"));
      params.push(tagParam(t));
    }
    return this.db.prepare(`SELECT * FROM memories
         WHERE ${wheres.join(" AND ")}
         ORDER BY created_at DESC LIMIT ?`).all(...params, limit);
  }
  filterSearchResultsByTags(results, tags) {
    if (!results.length)
      return [];
    const tagList = normalizeTags(tags).split(",").map((t) => t.trim()).filter(Boolean);
    if (!tagList.length)
      return results;
    const ids = results.map((r) => r.id);
    const idPlaceholders = ids.map(() => "?").join(",");
    const wheres = [
      `id IN (${idPlaceholders})`,
      "deleted_at IS NULL",
      activeValidUntilPredicate("valid_until")
    ];
    const params = [...ids];
    for (const tag of tagList) {
      wheres.push(tagPredicate("tags"));
      params.push(tagParam(tag));
    }
    const rows = this.db.prepare(`SELECT id, memory_type, content FROM memories WHERE ${wheres.join(" AND ")}`).all(...params);
    const shown = new Map(rows.map((row) => [row.id, showMemory(row)]));
    return results.filter((result) => shown.has(result.id)).map((result) => ({ ...result, display: shown.get(result.id) }));
  }
  getUniversalKnowledge(limit = 5) {
    return this.db.prepare(`SELECT * FROM memories
           WHERE deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}
           AND (tags NOT LIKE '%proj:%' OR tags IS NULL OR tags = '')
           AND (memory_type IS NULL OR memory_type NOT IN ('session_summary', 'progress'))
         ORDER BY max(min(CASE WHEN json_valid(metadata) AND json_type(metadata, '$.importance_score') IN ('integer','real') THEN (CASE WHEN json_extract(metadata, '$.importance_score') >= 1.0 THEN json_extract(metadata, '$.importance_score') / 2.0 ELSE json_extract(metadata, '$.importance_score') END) ELSE 0.50 END, 1.0), 0.0)
                  * COALESCE(strength, 1.0) DESC
         LIMIT ?`).all(limit);
  }
  getByHash(contentHash) {
    return this.db.prepare(`SELECT * FROM memories
         WHERE content_hash = ? AND deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}`).get(contentHash) ?? undefined;
  }
  getById(id) {
    return this.db.prepare(`SELECT * FROM memories
         WHERE id = ? AND deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}`).get(id) ?? undefined;
  }
  update(contentHash, updates) {
    const row = this.db.prepare("SELECT * FROM memories WHERE content_hash = ? AND deleted_at IS NULL").get(contentHash);
    if (!row)
      return false;
    const protectedFields = new Set(["content", "content_hash", "embedding", "id"]);
    for (const key of Object.keys(updates)) {
      if (protectedFields.has(key))
        return false;
    }
    const sets = [];
    const vals = [];
    if (updates.tags !== undefined) {
      sets.push("tags = ?");
      vals.push(normalizeTags(updates.tags));
    }
    if (updates.memory_type !== undefined) {
      sets.push("memory_type = ?");
      vals.push(updates.memory_type);
    }
    if (updates.metadata !== undefined) {
      let existing = {};
      try {
        existing = JSON.parse(row.metadata || "{}");
      } catch {}
      Object.assign(existing, updates.metadata);
      sets.push("metadata = ?");
      vals.push(validateMetadata(existing));
    }
    if (updates.strength !== undefined) {
      sets.push("strength = ?");
      vals.push(Math.max(0.3, Math.min(5, updates.strength)));
    }
    if (updates.valid_until !== undefined) {
      sets.push("valid_until = ?");
      vals.push(updates.valid_until);
    }
    if (updates.deleted_at !== undefined) {
      sets.push("deleted_at = ?");
      vals.push(updates.deleted_at);
    }
    if (!sets.length)
      return false;
    const [ts, iso] = nowTs();
    sets.push("updated_at = ?");
    vals.push(ts);
    sets.push("updated_at_iso = ?");
    vals.push(iso);
    vals.push(contentHash);
    this.db.prepare(`UPDATE memories SET ${sets.join(", ")} WHERE content_hash = ?`).run(...vals);
    return true;
  }
  rateQuality(contentHash, rating, feedback) {
    const row = this.db.prepare("SELECT metadata FROM memories WHERE content_hash = ? AND deleted_at IS NULL").get(contentHash);
    if (!row)
      return null;
    let meta = {};
    try {
      meta = JSON.parse(row.metadata || "{}");
    } catch {}
    const userScore = { "1": 1, "0": 0.5, "-1": 0 };
    const parsedExisting = Number(meta.quality_score);
    const existing = Number.isFinite(parsedExisting) ? parsedExisting : 0.5;
    const newScore = Math.round((0.6 * (userScore[rating] ?? 0.5) + 0.4 * existing) * 1e4) / 1e4;
    meta.quality_score = newScore;
    meta.quality_provider = "user";
    if (feedback)
      meta.quality_feedback = feedback;
    const [ts, iso] = nowTs();
    this.db.prepare("UPDATE memories SET metadata = ?, updated_at = ?, updated_at_iso = ? WHERE content_hash = ?").run(JSON.stringify(meta), ts, iso, contentHash);
    return newScore;
  }
  boostStrength(ids) {
    if (!ids.length)
      return;
    const nowTs2 = Math.floor(Date.now() / 1000);
    const stmt = this.db.prepare(`UPDATE memories
       SET strength = min(COALESCE(strength, 1.0) + 0.2, 5.0),
           last_accessed_at = ?,
           metadata = json_set(COALESCE(metadata, '{}'),
             '$.access_count',
             COALESCE(CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.access_count') END, 0) + 1)
       WHERE id = ?`);
    this.db.exec("PRAGMA busy_timeout = 50");
    try {
      this.transaction(() => ids.forEach((id) => stmt.run(nowTs2, id)));
    } catch {} finally {
      this.db.exec(`PRAGMA busy_timeout = ${BUSY_TIMEOUT_MS}`);
    }
  }
  boostStrengthFSRS(ids) {
    if (!ids.length)
      return;
    const nowTs2 = Math.floor(Date.now() / 1000);
    const selectStmt = this.db.prepare("SELECT strength, difficulty, due_date, metadata FROM memories WHERE id = ?");
    const updateStmt = this.db.prepare(`UPDATE memories
       SET strength = ?, difficulty = ?, due_date = ?,
           last_accessed_at = unixepoch('now'),
           metadata = ?
       WHERE id = ?`);
    this.transaction(() => {
      for (const id of ids) {
        const row = selectStmt.get(id);
        if (!row)
          continue;
        const strength = row.strength || 1;
        const difficulty = row.difficulty || 5;
        let accessCount = 0;
        try {
          const meta2 = JSON.parse(row.metadata || "{}");
          accessCount = Number(meta2.access_count) || 0;
        } catch {}
        const newStrength = Math.min(strength + 0.2, 5);
        let meta = {};
        try {
          meta = JSON.parse(row.metadata || "{}");
        } catch {}
        meta.access_count = accessCount + 1;
        updateStmt.run(newStrength, difficulty, row.due_date, JSON.stringify(meta), id);
      }
    });
  }
  getContentGuardrails() {
    const rows = this.db.prepare(`SELECT content FROM memories
         WHERE deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}
           AND memory_type = 'guardrail'
         ORDER BY COALESCE(strength, 1.0) DESC`).all();
    return rows.map((r) => r.content);
  }
  expandGraph(ids, excludeIds = [], limit = 2) {
    if (!ids.length)
      return [];
    const topIds = ids.slice(0, 3);
    const allIds = ids.length > 0 ? ids : topIds;
    const topPlaceholders = topIds.map(() => "?").join(",");
    const allPlaceholders = allIds.map(() => "?").join(",");
    const rows = this.db.prepare(`SELECT DISTINCT m2.id,
                '[' || COALESCE(m2.memory_type, 'general') || '] ' || replace(substr(m2.content, 1, 200), char(10), ' ') as display,
                edges.similarity
         FROM (
           SELECT mg.target_hash AS neighbor_hash, mg.similarity
           FROM memory_graph mg
           JOIN memories m ON m.content_hash = mg.source_hash
           WHERE m.id IN (${topPlaceholders})
             AND mg.relationship_type IN ('related', 'supports')
             AND mg.similarity > 0.6
           UNION
           SELECT mg.source_hash AS neighbor_hash, mg.similarity
           FROM memory_graph mg
           JOIN memories m ON m.content_hash = mg.target_hash
           WHERE m.id IN (${topPlaceholders})
             AND mg.relationship_type IN ('related', 'supports')
             AND mg.similarity > 0.6
         ) edges
         JOIN memories m2 ON m2.content_hash = edges.neighbor_hash
         WHERE m2.id NOT IN (${allPlaceholders})
           AND m2.deleted_at IS NULL
           AND (m2.memory_type IS NULL OR m2.memory_type NOT IN ('session_summary', 'progress'))
           AND (m2.tags IS NULL OR m2.tags NOT LIKE '%session-summary%')
         ORDER BY edges.similarity DESC
         LIMIT ?`).all(...topIds, ...topIds, ...allIds, limit);
    return rows.map((r) => ({
      id: r.id,
      display: r.display,
      score: r.similarity
    }));
  }
  getGraphNeighbors(contentHash) {
    return this.db.prepare(`SELECT * FROM memory_graph
         WHERE source_hash = ? OR target_hash = ?
         ORDER BY similarity DESC`).all(contentHash, contentHash);
  }
  logFeedback(feedbackDir, data) {
    if (!existsSync(feedbackDir))
      mkdirSync(feedbackDir, { recursive: true });
    const feedbackFile = join(feedbackDir, "feedback.jsonl");
    const entry = {
      ts: Math.floor(Date.now() / 1000),
      type: "plugin_retrieval",
      ...data
    };
    appendFileSync(feedbackFile, JSON.stringify(entry) + `
`);
  }
  storeWorkingMemory(rawContent, project, extraTags = []) {
    const secret = isSecret(rawContent);
    const content = scrubSecrets(rawContent);
    const tags = [
      `proj:${project}`,
      "type:working_memory",
      "source:opencode",
      ...extraTags
    ].join(",");
    const contentHash = computeContentHash(content);
    const [ts, iso] = nowTs();
    const metadata = secret ? JSON.stringify({ importance_score: IMPORTANCE_BASELINE }) : "{}";
    this.db.prepare(`INSERT OR IGNORE INTO memories
         (content_hash, content, tags, memory_type, metadata,
          strength, created_at, created_at_iso, updated_at, updated_at_iso)
         VALUES (?, ?, ?, 'working_memory', ?, 1.0, ?, ?, ?, ?)`).run(contentHash, content, tags, metadata, ts, iso, ts, iso);
  }
  getStats() {
    const active = this.db.prepare("SELECT COUNT(*) as c FROM memories WHERE deleted_at IS NULL").get().c;
    const deleted = this.db.prepare("SELECT COUNT(*) as c FROM memories WHERE deleted_at IS NOT NULL").get().c;
    const edges = this.db.prepare("SELECT COUNT(*) as c FROM memory_graph").get().c;
    const typeRows = this.db.prepare("SELECT memory_type, COUNT(*) as cnt FROM memories WHERE deleted_at IS NULL GROUP BY memory_type").all();
    return {
      active,
      deleted,
      edges,
      types: typeRows.map((r) => ({ type: r.memory_type || "none", count: r.cnt }))
    };
  }
}

// src/hooks/session-start.ts
import { basename, dirname as dirname2, join as join4 } from "path";
import { existsSync as existsSync4, readFileSync as readFileSync2 } from "fs";
import { homedir as homedir3 } from "os";

// src/lib/daemon.ts
var exports_daemon = {};
__export(exports_daemon, {
  startDaemon: () => startDaemon,
  semanticSearch: () => semanticSearch,
  rerank: () => rerank,
  health: () => health,
  classify: () => classify
});
import { connect } from "net";
import { spawn } from "child_process";
import { existsSync as existsSync2, statSync } from "fs";
import { join as join2 } from "path";
var _UID = process.getuid?.() ?? process.pid;
var RUNTIME_DIR = process.env.B12_EMBED_RUNTIME_DIR || "/tmp";
var SOCKET_PATH = join2(RUNTIME_DIR, `b12-embed-${_UID}.sock`);
var REQUEST_TIMEOUT = 4000;
var BATCH_TIMEOUT = 15000;
var BUFFER_SIZE = 1024 * 1024;
function disabled() {
  return process.env.B12_DISABLE_DAEMON === "1" || process.env.B12_DISABLE_DAEMON === "true";
}
function socketLooksSafe() {
  try {
    const st = statSync(SOCKET_PATH);
    const mode = st.mode & 511;
    if (st.uid !== _UID)
      return false;
    if ((mode & 63) !== 0)
      return false;
    return typeof st.isSocket === "function" ? st.isSocket() : true;
  } catch {
    return false;
  }
}
function socketRequest(payload, timeout) {
  if (disabled() || !socketLooksSafe())
    return Promise.resolve(null);
  return new Promise((resolve) => {
    const socket = connect(SOCKET_PATH);
    let buffer = Buffer.alloc(0);
    let settled = false;
    const timer = setTimeout(() => {
      settled = true;
      socket.destroy();
      resolve(null);
    }, timeout);
    socket.on("data", (data) => {
      buffer = Buffer.concat([buffer, data]);
      if (buffer.length > BUFFER_SIZE) {
        settled = true;
        clearTimeout(timer);
        socket.destroy();
        resolve(null);
        return;
      }
      const nlIdx = buffer.indexOf(10);
      if (nlIdx === -1)
        return;
      settled = true;
      clearTimeout(timer);
      socket.destroy();
      const line = buffer.subarray(0, nlIdx).toString("utf-8");
      try {
        resolve(JSON.parse(line));
      } catch {
        resolve(null);
      }
    });
    socket.on("error", () => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        resolve(null);
      }
    });
    socket.on("close", () => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        resolve(null);
      }
    });
    socket.write(JSON.stringify(payload) + `
`);
  });
}
async function health() {
  const res = await socketRequest({ op: "health" }, REQUEST_TIMEOUT);
  if (!res || !res.ok)
    return { alive: false };
  return {
    alive: true,
    uptime: res.uptime,
    requests_served: res.requests_served
  };
}
async function semanticSearch(query, dbPath, limit = 10) {
  const res = await socketRequest({ op: "semantic_search", query, db_path: dbPath, limit }, BATCH_TIMEOUT);
  if (!res?.ok || !Array.isArray(res.results))
    return [];
  return res.results;
}
async function rerank(query, dbPath, ids) {
  const res = await socketRequest({ op: "rerank", query, db_path: dbPath, ids }, REQUEST_TIMEOUT);
  if (!res?.ok || !Array.isArray(res.ranked_ids))
    return [];
  return res.ranked_ids;
}
async function classify(text) {
  const res = await socketRequest({ op: "classify", text }, REQUEST_TIMEOUT);
  if (!res?.ok || !res.type)
    return null;
  return { type: res.type, confidence: res.confidence ?? 0 };
}
function background(python, script, args = []) {
  if (!existsSync2(python) || !existsSync2(script))
    return;
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => /^(PATH|HOME|TMPDIR|LANG|LC_.+|(B12|MCP|HF|XDG)_.+)$/.test(name) && !/KEY|TOKEN|SECRET|PASSWORD/.test(name)));
  spawn(python, [script, ...args], { detached: true, stdio: "ignore", env }).on("error", () => {}).unref();
}
async function startDaemon(python, scriptDir) {
  if (disabled())
    return;
  if (!(await health()).alive)
    background(python, join2(scriptDir, "embed_daemon.py"));
  background(python, join2(scriptDir, "embedding_backfill.py"), ["--if-due", "3600", "--limit", "200", "--wait-daemon", "120", "--quiet"]);
}

// src/lib/python.ts
import { execFile } from "child_process";
import { appendFileSync as appendFileSync2, existsSync as existsSync3, mkdirSync as mkdirSync2 } from "fs";
import { join as join3 } from "path";
import { homedir as homedir2 } from "os";
function runPython(script, args, input, timeout) {
  const hookDir = process.env.B12_HOOK_DIR || join3(homedir2(), ".B12", "hooks");
  const venvPython = join3(homedir2(), ".local", "b12-venv", "bin", "python3");
  const { PATH: PATH2, HOME, B12_DISABLE_PII_SCRUB } = process.env;
  return new Promise((resolve, reject) => {
    const child = execFile(existsSync3(venvPython) ? venvPython : "python3", [join3(hookDir, "scripts", script), ...args], { timeout, maxBuffer: Infinity, env: { PATH: PATH2, HOME, B12_DISABLE_PII_SCRUB, PYTHONUTF8: "1" } }, (err, stdout, stderr) => {
      if (!err)
        resolve(stdout);
      else if (err.killed)
        reject(new Error(`stopped after ${timeout} ms`));
      else
        reject(new Error(stderr.trim().split(`
`).pop() || err.message));
    });
    child.stdin.on("error", () => {});
    child.stdin.end(input);
  });
}
function logError(what, err) {
  try {
    const dir = join3(process.env.B12_DATA_DIR || join3(homedir2(), ".B12"), "memory-logs");
    mkdirSync2(dir, { recursive: true });
    const reason = scrubSecrets(String(err)).replace(/\s+/g, " ");
    appendFileSync2(join3(dir, "memory-errors.log"), `[${new Date().toISOString()}] OpenCode ${what}: ${reason}
`);
  } catch {}
}

// src/hooks/session-start.ts
var CHAR_BUDGET = 6000;
function b12Base() {
  return process.env.B12_DATA_DIR || join4(homedir3(), ".B12");
}
function b12HookDir(base) {
  return process.env.B12_HOOK_DIR || join4(base, "hooks");
}
function parentProject(directory) {
  for (let dir = directory;dir && dir !== dirname2(dir) && dir !== homedir3(); dir = dirname2(dir)) {
    if ([".git", "package.json", "Cargo.toml", "go.mod", "pyproject.toml"].some((mark) => existsSync4(join4(dir, mark)))) {
      return basename(dir) === basename(directory) ? "" : basename(dir);
    }
  }
  return "";
}
async function sessionStart(project, sessionId, db, directory = "") {
  const B12_BASE = b12Base();
  const B12_HOOK_DIR = b12HookDir(B12_BASE);
  startDaemon(join4(homedir3(), ".local", "b12-venv", "bin", "python3"), join4(B12_HOOK_DIR, "scripts")).catch(() => {});
  const sections = [`## B12 Memory
Session: ${sessionId}`];
  let totalChars = sections[0].length;
  const profilePath = join4(B12_BASE, "user-profile.md");
  if (existsSync4(profilePath))
    try {
      const profile = scrubSecrets(readFileSync2(profilePath, "utf-8").trim());
      if (profile && totalChars + profile.length < CHAR_BUDGET) {
        sections.push(`## User Profile
${profile}`);
        totalChars += profile.length;
      }
    } catch (err) {
      logError("profile", err);
    }
  const summaryDir = join4(B12_BASE, "memory-summaries");
  const summaryFile = project ? join4(summaryDir, `${project}-latest.md`) : null;
  if (summaryFile && existsSync4(summaryFile))
    try {
      const summary = scrubSecrets(readFileSync2(summaryFile, "utf-8").trim());
      const end = summary.length > 1500 ? summary.lastIndexOf(`
`, 1500) : -1;
      const clipped = summary.slice(0, end > 0 ? end : 1500);
      const section = `## Last Session Summary
${clipped}`;
      const whose = /^(?:Project: .*\| Session|- \*\*Session\*\*): (\S+)/m.exec(summary)?.[1];
      const forgotten = db !== null && whose !== undefined && sessionForgotten(db.path, whose);
      if (clipped && !forgotten && totalChars + section.length < CHAR_BUDGET) {
        sections.push(section);
        totalChars += section.length;
      }
    } catch (err) {
      logError("last summary", err);
    }
  if (db)
    try {
      const memories = (await runPython("start_memories.py", [db.path, project, parentProject(directory)], "", 2000)).trim();
      const section = `## ${memories}`;
      if (memories && totalChars + section.length < CHAR_BUDGET) {
        sections.push(section);
        totalChars += section.length;
      }
    } catch (err) {
      logError("start list", err);
    }
  if (db)
    try {
      const text = db.getContentGuardrails().slice(0, 3).join(`
`);
      if (text && totalChars + text.length < CHAR_BUDGET) {
        sections.push(`## Content Guardrails
${text}`);
        totalChars += text.length;
      }
    } catch (err) {
      logError("guardrails", err);
    }
  const feedbackDir = join4(B12_BASE, "memory-staging");
  const feedbackFile = join4(feedbackDir, "feedback.jsonl");
  if (existsSync4(feedbackFile)) {
    try {
      const lines = readFileSync2(feedbackFile, "utf-8").split(`
`).filter((l) => l.trim()).slice(-20);
      const lowRated = lines.map((l) => {
        try {
          return JSON.parse(l);
        } catch {
          return null;
        }
      }).filter((e) => e != null && e.rating === "-1").slice(0, 3);
      if (lowRated.length > 0) {
        const text = lowRated.map((e) => `- ${scrubSecrets(String(e.query || "")).slice(0, 80)}: ${scrubSecrets(String(e.feedback || "low quality"))}`).join(`
`);
        if (totalChars + text.length < CHAR_BUDGET) {
          sections.push(`## Recent Feedback (Low Quality)
${text}`);
          totalChars += text.length;
        }
      }
    } catch {}
  }
  let result = sections.join(`

`);
  if (result.length > CHAR_BUDGET) {
    result = result.slice(0, CHAR_BUDGET);
  }
  return result;
}

// src/hooks/message-retrieval.ts
import { join as join5 } from "path";
import { homedir as homedir4 } from "os";
import { platform as platform2 } from "process";
var B12_BASE = process.env.B12_DATA_DIR || join5(homedir4(), ".B12");
var B12_HOOK_DIR = process.env.B12_HOOK_DIR || join5(B12_BASE, "hooks");
var SEMANTIC_CANDIDATE_LIMIT = 25;
var MAX_KEYWORDS = 30;
var DAEMON_BUDGET_MS = 800;
function within(ms, work, otherwise) {
  let timer;
  const late = new Promise((resolve) => {
    timer = setTimeout(() => resolve(otherwise), ms);
  });
  return Promise.race([work, late]).finally(() => clearTimeout(timer));
}
var STOPWORDS_EN = new Set([
  "the",
  "a",
  "an",
  "is",
  "are",
  "was",
  "were",
  "be",
  "been",
  "being",
  "have",
  "has",
  "had",
  "do",
  "does",
  "did",
  "will",
  "would",
  "could",
  "should",
  "may",
  "might",
  "shall",
  "can",
  "to",
  "of",
  "in",
  "for",
  "on",
  "with",
  "at",
  "by",
  "from",
  "as",
  "into",
  "through",
  "during",
  "before",
  "after",
  "above",
  "below",
  "between",
  "out",
  "off",
  "over",
  "under",
  "again",
  "further",
  "then",
  "once",
  "here",
  "there",
  "when",
  "where",
  "why",
  "how",
  "all",
  "both",
  "each",
  "few",
  "more",
  "most",
  "other",
  "some",
  "such",
  "no",
  "nor",
  "not",
  "only",
  "own",
  "same",
  "so",
  "than",
  "too",
  "very",
  "just",
  "because",
  "but",
  "and",
  "or",
  "if",
  "while",
  "this",
  "that",
  "these",
  "those",
  "it",
  "its",
  "what",
  "which",
  "who",
  "whom",
  "i",
  "me",
  "my",
  "we",
  "our",
  "you",
  "your",
  "he",
  "him",
  "his",
  "she",
  "her",
  "they",
  "them",
  "their",
  "about",
  "up",
  "also",
  "like",
  "get",
  "make",
  "go",
  "know",
  "take",
  "see",
  "come",
  "think",
  "look",
  "want",
  "give",
  "use",
  "find",
  "tell",
  "ask",
  "work",
  "seem",
  "feel",
  "try",
  "leave",
  "call",
  "keep",
  "let",
  "begin",
  "show",
  "hear",
  "play",
  "run",
  "move",
  "live",
  "believe",
  "bring",
  "happen",
  "write",
  "provide",
  "sit",
  "stand",
  "lose",
  "pay",
  "meet",
  "include",
  "continue",
  "set",
  "learn",
  "change",
  "lead",
  "understand",
  "watch",
  "follow",
  "stop",
  "create",
  "speak",
  "read",
  "allow",
  "add",
  "spend",
  "grow",
  "open",
  "walk",
  "win",
  "offer",
  "remember",
  "love",
  "consider",
  "appear",
  "buy",
  "wait",
  "serve",
  "die",
  "send",
  "expect",
  "build",
  "stay",
  "fall",
  "cut",
  "reach",
  "kill",
  "remain",
  "suggest",
  "raise",
  "pass",
  "sell",
  "require",
  "report",
  "decide",
  "pull",
  "really",
  "much",
  "thing",
  "any",
  "even"
]);
var STOPWORDS_TR = new Set([
  "bir",
  "bu",
  "\u015Fu",
  "da",
  "de",
  "ve",
  "ile",
  "i\xE7in",
  "ama",
  "fakat",
  "yada",
  "veya",
  "gibi",
  "kadar",
  "daha",
  "en",
  "\xE7ok",
  "az",
  "her",
  "hi\xE7",
  "baz\u0131",
  "t\xFCm",
  "hepsi",
  "b\xFCt\xFCn",
  "ba\u015Fka",
  "sonra",
  "\xF6nce",
  "ilk",
  "son",
  "yeni",
  "eski",
  "b\xFCy\xFCk",
  "k\xFC\xE7\xFCk",
  "iyi",
  "k\xF6t\xFC",
  "uzun",
  "k\u0131sa",
  "genel",
  "\xF6zel",
  "ayn\u0131",
  "farkl\u0131",
  "nas\u0131l",
  "neden",
  "ni\xE7in",
  "nerede",
  "ne zaman",
  "kim",
  "ne",
  "hangi",
  "ka\xE7",
  "nas\u0131l",
  "kez",
  "olarak",
  "\xFCzere",
  "gibi",
  "sanki",
  "ben",
  "sen",
  "o",
  "biz",
  "siz",
  "onlar",
  "benim",
  "senin",
  "onun",
  "bizim",
  "sizin",
  "onlar\u0131n",
  "bana",
  "sana",
  "ona",
  "bize",
  "size",
  "onlara",
  "beni",
  "seni",
  "onu",
  "bizi",
  "sizi",
  "onlar\u0131",
  "benle",
  "senle",
  "onla",
  "bizle",
  "sizle",
  "onlarla",
  "evet",
  "hay\u0131r",
  "belki",
  "tabii",
  "tamam",
  "olur",
  "olmaz",
  "iyi",
  "g\xFCzel",
  "peki",
  "demek",
  "var",
  "yok",
  "mi",
  "m\u0131",
  "mu",
  "m\xFC"
]);
var ALL_STOPWORDS = new Set([...STOPWORDS_EN, ...STOPWORDS_TR]);
function getDbPath2() {
  const home = homedir4();
  if (platform2 === "darwin") {
    return join5(home, "Library", "Application Support", "mcp-memory", "sqlite_vec.db");
  }
  if (platform2 === "win32") {
    return join5(home, "AppData", "Local", "mcp-memory", "sqlite_vec.db");
  }
  return join5(home, ".local", "share", "mcp-memory", "sqlite_vec.db");
}
function extractKeywords(text) {
  const words = text.toLowerCase().replace(/[^\w\u00C0-\u024F\u1E00-\u1EFF]/g, " ").split(/\s+/).filter((w) => w.length >= 3 && !ALL_STOPWORDS.has(w));
  return [...new Set(words)];
}
function isGreeting(text) {
  const t = text.toLowerCase().trim();
  const exactGreetings = new Set([
    "hi",
    "hello",
    "hey",
    "merhaba",
    "selam",
    "naber",
    "nas\u0131ls\u0131n",
    "good morning",
    "good afternoon",
    "good evening",
    "g\xFCnayd\u0131n",
    "iyi g\xFCnler",
    "iyi ak\u015Famlar"
  ]);
  if (exactGreetings.has(t.replace(/[!.?]+$/g, "")))
    return true;
  return /^(hi|hello|hey|merhaba|selam)[!.?]?\s+(there|again|dostum|arkada\u015F\u0131m)[!.?]?$/i.test(t);
}
function isSlashCommand(text) {
  return text.trim().startsWith("/");
}
function isShortCommand(text) {
  const normalized = text.toLowerCase().trim().replace(/[!.?]+$/g, "");
  return new Set([
    "ok",
    "yes",
    "no",
    "evet",
    "hay\u0131r",
    "tamam",
    "done",
    "continue",
    "devam",
    "yap"
  ]).has(normalized);
}
function shouldAttemptMessageRetrieval(text) {
  const userMessage = text.trim();
  if (!userMessage)
    return false;
  return !isGreeting(userMessage) && !isSlashCommand(userMessage) && !isShortCommand(userMessage);
}
async function messageRetrieval(userMessage, project, db, semanticClient = exports_daemon, sessionId = null) {
  const startTime = Date.now();
  if (!shouldAttemptMessageRetrieval(userMessage)) {
    return "";
  }
  userMessage = scrubSecrets(userMessage);
  const keywords = extractKeywords(userMessage.replace(/\[REDACTED:\w+\]/g, " ")).slice(0, MAX_KEYWORDS);
  if (keywords.length === 0)
    return "";
  const daemonTimeLeft = () => Math.max(0, startTime + DAEMON_BUDGET_MS - Date.now());
  const rawQuery = keywords.join(" ");
  let ftsResults = db.search({
    query: rawQuery,
    mode: "hybrid",
    tags: [`proj:${project}`],
    limit: 10,
    boost: false
  });
  let semanticResults = [];
  try {
    const daemonAlive = await within(daemonTimeLeft(), semanticClient.health(), { alive: false });
    if (daemonAlive.alive) {
      const semanticCandidates = await within(daemonTimeLeft(), semanticClient.semanticSearch(keywords.join(" "), getDbPath2(), SEMANTIC_CANDIDATE_LIMIT), []);
      semanticResults = db.filterSearchResultsByTags(semanticCandidates, [`proj:${project}`]).slice(0, 5);
    }
  } catch {}
  const mergedMap = new Map;
  for (const r of ftsResults) {
    mergedMap.set(r.id, { display: r.display, score: r.score });
  }
  for (const r of semanticResults) {
    const existing = mergedMap.get(r.id);
    if (existing) {
      mergedMap.set(r.id, {
        display: existing.display,
        score: Math.max(existing.score, r.score) * 1.1
      });
    } else {
      mergedMap.set(r.id, { display: r.display, score: r.score * 0.8 });
    }
  }
  const merged = [...mergedMap.entries()].map(([id, v]) => ({ id, ...v })).sort((a, b) => b.score - a.score).slice(0, 5);
  if (merged.length === 0)
    return "";
  let reranked = false;
  if (merged.length > 1) {
    try {
      const rankedIds = await within(daemonTimeLeft(), semanticClient.rerank(keywords.join(" "), getDbPath2(), merged.map((m) => m.id)), []);
      if (rankedIds.length > 0) {
        reranked = true;
        const idOrder = new Map(rankedIds.map((id, i) => [id, i]));
        merged.sort((a, b) => {
          const oa = idOrder.get(a.id) ?? 999;
          const ob = idOrder.get(b.id) ?? 999;
          return oa - ob;
        });
      }
    } catch {}
  }
  db.boostStrength(merged.map((m) => m.id));
  const latencyMs = Date.now() - startTime;
  const stagingDir = join5(B12_BASE, "memory-staging");
  if (sessionId && !sessionForgotten(db.path, sessionId))
    try {
      db.logFeedback(stagingDir, {
        query: userMessage.slice(0, 200),
        keywords: keywords.join(","),
        resultCount: merged.length,
        reranked,
        queryMode: "hybrid",
        skipReason: "",
        searchSource: "plugin",
        latencyMs,
        project,
        session_id: sessionId
      });
    } catch {}
  const lines = merged.map((m) => `${m.display} (score: ${m.score.toFixed(2)})`);
  return `## Relevant Memories
${lines.join(`
`)}`;
}

// src/hooks/tag-enforce.ts
import { join as join6 } from "path";
import { homedir as homedir5 } from "os";
var B12_BASE2 = process.env.B12_DATA_DIR || join6(homedir5(), ".B12");
function tagEnforce(input, output, project, setupContext) {
  if (input.tool !== "B12_memory_store" && input.tool !== "mcp__B12__memory_store")
    return;
  const args = output.args;
  let metadataRaw = args.metadata;
  if (typeof metadataRaw === "string") {
    try {
      metadataRaw = JSON.parse(metadataRaw);
    } catch {}
  }
  const metadata = metadataRaw && typeof metadataRaw === "object" && !Array.isArray(metadataRaw) ? { ...metadataRaw } : {};
  let tags = [];
  const metadataTags = metadata.tags;
  if (typeof metadataTags === "string") {
    tags = metadataTags.split(",").map((t) => t.trim()).filter(Boolean);
  } else if (Array.isArray(metadataTags)) {
    tags = metadataTags.map(String).map((t) => t.trim()).filter(Boolean);
  } else if (typeof args.tags === "string") {
    tags = args.tags.split(",").map((t) => t.trim()).filter(Boolean);
  } else if (Array.isArray(args.tags)) {
    tags = args.tags.map(String).map((t) => t.trim()).filter(Boolean);
  }
  let hasProj = tags.some((t) => t.startsWith("proj:"));
  let hasUser = tags.some((t) => t.startsWith("user:"));
  if (!hasProj && project) {
    tags.push(`proj:${project}`);
    hasProj = true;
  }
  if (!hasUser) {
    if (setupContext) {
      tags.push(`user:${setupContext}`);
    } else {
      tags.push("user:universal");
    }
    hasUser = true;
  }
  metadata.tags = tags;
  args.metadata = metadata;
  if (input.tool === "mcp__B12__memory_store") {
    delete args.tags;
  } else {
    args.tags = tags.join(",");
  }
}

// src/hooks/post-tool.ts
import { join as join8, basename as basename3, relative, isAbsolute } from "path";
import { homedir as homedir6 } from "os";

// src/lib/state.ts
import { appendFileSync as appendFileSync3, existsSync as existsSync5, mkdirSync as mkdirSync3, readdirSync, readFileSync as readFileSync3, renameSync, rmdirSync, statSync as statSync2, unlinkSync, writeFileSync } from "fs";
import { join as join7, dirname as dirname3 } from "path";
import { randomUUID } from "crypto";
var MAX_ACTIVE_FILES = 20;
var MAX_MODIFIED_FILES = 15;
var MAX_SEARCH_PATTERNS = 10;
var FEEDBACK_MAX_LINES = 5000;
var FEEDBACK_TRIM_TO = 2500;
async function atomicWrite(filePath, content) {
  const dir = dirname3(filePath);
  if (!existsSync5(dir)) {
    mkdirSync3(dir, { recursive: true });
  }
  const tmpPath = `${filePath}.${process.pid}.${Date.now()}.${randomUUID()}.tmp`;
  writeFileSync(tmpPath, content);
  renameSync(tmpPath, filePath);
}
async function atomicWriteJSON(filePath, data) {
  await atomicWrite(filePath, JSON.stringify(data, null, 2) + `
`);
}
function createWorkingMemory(sessionId) {
  return {
    active_files: [],
    modified_files: [],
    search_patterns: [],
    session_id: sessionId,
    updated_at: Date.now()
  };
}
function addActiveFile(memory, filePath) {
  const filtered = memory.active_files.filter((f) => f !== filePath);
  filtered.unshift(filePath);
  return {
    ...memory,
    active_files: filtered.slice(0, MAX_ACTIVE_FILES),
    updated_at: Date.now()
  };
}
function addModifiedFile(memory, filePath) {
  const filtered = memory.modified_files.filter((f) => f !== filePath);
  filtered.unshift(filePath);
  return {
    ...memory,
    modified_files: filtered.slice(0, MAX_MODIFIED_FILES),
    updated_at: Date.now()
  };
}
function addSearchPattern(memory, pattern) {
  const filtered = memory.search_patterns.filter((p) => p !== pattern);
  filtered.unshift(pattern);
  return {
    ...memory,
    search_patterns: filtered.slice(0, MAX_SEARCH_PATTERNS),
    updated_at: Date.now()
  };
}
async function loadWorkingMemory(stagingDir) {
  const filePath = join7(stagingDir, "working-memory.json");
  if (!existsSync5(filePath))
    return null;
  try {
    return JSON.parse(readFileSync3(filePath, "utf-8"));
  } catch {
    return null;
  }
}
async function saveWorkingMemory(stagingDir, memory) {
  const filePath = join7(stagingDir, "working-memory.json");
  await atomicWriteJSON(filePath, memory);
}
function deleteOldSessions(projectDir, current) {
  const limit = Date.now() - 30 * 86400000;
  try {
    for (const folder of readdirSync(projectDir, { withFileTypes: true })) {
      if (!folder.isDirectory() || !/^ses_\w+$/.test(folder.name) || folder.name === current)
        continue;
      const path = join7(projectDir, folder.name);
      try {
        const files = readdirSync(path, { withFileTypes: true });
        if (files.length === 0 || !files.every((file) => file.isFile() && statSync2(join7(path, file.name)).mtimeMs < limit))
          continue;
        for (const file of files)
          unlinkSync(join7(path, file.name));
        rmdirSync(path);
      } catch {}
    }
  } catch {}
}
async function appendFeedback(stagingDir, entry) {
  const filePath = join7(stagingDir, "feedback.jsonl");
  if (!existsSync5(stagingDir)) {
    mkdirSync3(stagingDir, { recursive: true });
  }
  appendFileSync3(filePath, JSON.stringify(entry) + `
`);
  const lines = readFileSync3(filePath, "utf-8").split(`
`).filter((l) => l.trim().length > 0);
  if (lines.length > FEEDBACK_MAX_LINES) {
    await atomicWrite(filePath, lines.slice(-FEEDBACK_TRIM_TO).join(`
`) + `
`);
  }
}

// src/hooks/post-tool.ts
function getB12Base() {
  return process.env.B12_DATA_DIR || join8(homedir6(), ".B12");
}
function projectRelativePath(filePath, cwd) {
  if (!filePath)
    return "";
  if (!isAbsolute(filePath))
    return filePath;
  const rel = relative(cwd, filePath);
  if (!rel || rel.startsWith("..") || isAbsolute(rel))
    return filePath;
  return rel;
}
async function postTool(input, output, deps) {
  const { db, project, cwd, sessionId, workingMemory } = deps;
  const toolName = input.tool;
  const result = { workingMemory, surfaced: undefined };
  if (toolName === "B12_memory_store" || toolName === "mcp__B12__memory_store" || toolName === "B12_memory_search" || toolName === "mcp__B12__memory_search" || toolName === "B12_memory_update" || toolName === "mcp__B12__memory_update") {
    return result;
  }
  let entity = "";
  let entityType = "file";
  if (toolName === "read" || toolName === "edit" || toolName === "write") {
    const fp = input.args.filePath || output.args.filePath || "";
    if (fp) {
      entity = projectRelativePath(fp, cwd);
      if (toolName === "edit" || toolName === "write") {
        entityType = "modified";
      }
    }
  } else if (toolName === "glob" || toolName === "grep") {
    const pattern = input.args.pattern || "";
    if (pattern) {
      entity = scrubSecrets(pattern).slice(0, 80);
      entityType = "search";
    }
  }
  if (toolName === "apply_patch") {
    const files = output.args.metadata?.files ?? [];
    for (const file of files) {
      entity = projectRelativePath(file.movePath || file.filePath, cwd);
      entityType = "modified";
      result.workingMemory = addActiveFile(addModifiedFile(result.workingMemory, entity), entity);
    }
  }
  if (entity) {
    if (entityType === "modified") {
      result.workingMemory = addModifiedFile(result.workingMemory, entity);
      result.workingMemory = addActiveFile(result.workingMemory, entity);
    } else if (entityType === "file") {
      result.workingMemory = addActiveFile(result.workingMemory, entity);
    } else if (entityType === "search") {
      result.workingMemory = addSearchPattern(result.workingMemory, entity);
    }
    const stagingDir = deps.stagingDir || join8(getB12Base(), "memory-staging");
    await saveWorkingMemory(stagingDir, result.workingMemory);
  }
  if (toolName === "read" || toolName === "edit") {
    const filePath = input.args.filePath || output.args.filePath || "";
    if (filePath) {
      const memResults = db.search({
        query: basename3(filePath),
        tags: [`proj:${project}`],
        limit: 3
      });
      if (memResults.length > 0) {
        result.surfaced = [`## From B12: memories about ${basename3(filePath)} (not part of the file)`, ...memResults.map((m) => m.display)].join(`
`);
      }
    }
  }
  try {
    const stagingDir = deps.stagingDir || join8(getB12Base(), "memory-staging");
    await appendFeedback(stagingDir, {
      timestamp: Math.floor(Date.now() / 1000),
      session_id: sessionId,
      type: "tool_usage",
      data: { tool: toolName, entity, entityType }
    });
  } catch {}
  return result;
}

// src/hooks/pre-compact.ts
import { join as join9 } from "path";
import { mkdirSync as mkdirSync4, writeFileSync as writeFileSync2, readdirSync as readdirSync2, statSync as statSync3, unlinkSync as unlinkSync2, renameSync as renameSync2 } from "fs";
import { homedir as homedir7 } from "os";

// src/lib/captures.ts
var answered = new Map;
function storeCaptures(db, sessionId, captures, places) {
  const done = answered.get(sessionId) ?? new Set;
  answered.set(sessionId, done);
  for (const { text, row } of captures) {
    if (places <= 0)
      break;
    const key = computeContentHash(text);
    if (done.has(key))
      continue;
    try {
      if (!db.store({ ...row, keepExisting: true }).existed)
        places--;
      done.add(key);
    } catch (err) {
      if (isRefusedAsForgotten(err))
        break;
      logError("store", err);
      if (isBusy(err))
        break;
      places--;
    }
  }
}

// src/lib/statements.ts
var STORED_AS = {
  implicit_decision: { category: "decision", score: 8 },
  tool_pref: { category: "preference", score: 9 }
};
var MAX_CHARS = 150000;
var known = new Map;
var failed = new Map;
async function extractStatements(texts, timeout = 1e4) {
  const fresh = [];
  let room = MAX_CHARS;
  for (const text of [...new Set(texts)].reverse()) {
    if (known.has(text))
      continue;
    const size = Math.min(text.length, 1e5);
    if (fresh.length === 1000 || fresh.length > 0 && size > room)
      break;
    fresh.unshift(text);
    room -= size;
  }
  if (fresh.length > 0) {
    try {
      const lists = JSON.parse(await runPython("opencode_extract.py", [], JSON.stringify({ texts: fresh }), timeout));
      if (lists?.length !== fresh.length)
        throw new Error("unexpected output");
      fresh.forEach((text, i) => known.set(text, lists[i].map((found) => ({ ...found, ...STORED_AS[found.category] }))));
    } catch (err) {
      logError("extraction", err);
      for (const text of fresh) {
        failed.set(text, (failed.get(text) ?? 0) + 1);
        if (failed.get(text) === 2)
          known.set(text, []);
      }
    }
  }
  return texts.map((text) => known.get(text) ?? []);
}

// src/hooks/pre-compact.ts
var CHAR_BUDGET2 = 8000;
function getB12Base2() {
  return process.env.B12_DATA_DIR || join9(homedir7(), ".B12");
}
var PRIORITY_WEIGHTS = {
  decision: 10,
  preference: 10,
  error: 9,
  correction: 9,
  blocker: 9,
  learning: 8,
  architecture: 7,
  workflow: 6,
  file_convention: 6,
  reasoning: 6,
  content: 6,
  infrastructure: 5
};
async function preCompact(messages, sessionId, project, cwd, db, modifiedFiles = [], isSubagent = false) {
  if (sessionForgotten(db.path, sessionId))
    return "";
  const stagingDir = join9(getB12Base2(), "memory-staging");
  const scoredItems = [];
  const userMessages = [];
  const replies = [];
  const filesModified = new Set;
  for (const file of modifiedFiles) {
    if (file && file.trim())
      filesModified.add(file.trim());
  }
  for (const msg of messages) {
    if (msg.role === "user") {
      const text = scrubSecrets(msg.content.trim());
      if (text)
        userMessages.push(text.slice(0, 300));
    } else if (msg.role === "assistant") {
      const text = msg.content.trim();
      if (text.length >= 100)
        replies.push(text);
    }
  }
  for (const ext of (await extractStatements(replies)).flat()) {
    const priority = Math.max(ext.score, PRIORITY_WEIGHTS[ext.category] ?? 2);
    scoredItems.push({ priority, category: ext.category, text: ext.content });
  }
  if (sessionForgotten(db.path, sessionId))
    return "";
  scoredItems.reverse().sort((a, b) => b.priority - a.priority);
  const seen = new Set;
  const uniqueItems = [];
  for (const item of scoredItems) {
    const key = item.text.slice(0, 80);
    if (!seen.has(key)) {
      uniqueItems.push(item);
      seen.add(key);
    }
  }
  const lines = [];
  lines.push(`Project: ${project}`);
  lines.push(`Session: ${sessionId}`);
  lines.push(`User messages: ${userMessages.length}`);
  lines.push("");
  lines.push("USER REQUESTS:");
  for (const msg of userMessages.slice(-10)) {
    lines.push(`  - ${msg.slice(0, 200)}`);
  }
  lines.push("");
  let charUsed = lines.join(`
`).length;
  lines.push("RECENT WORK:");
  for (const item of uniqueItems) {
    const entry = `  [${item.category}] ${item.text}`;
    if (charUsed + entry.length > CHAR_BUDGET2)
      break;
    lines.push(entry);
    charUsed += entry.length;
  }
  lines.push("");
  if (filesModified.size > 0) {
    lines.push("FILES MODIFIED:");
    for (const f of [...filesModified].sort().slice(0, 20)) {
      lines.push(`  - ${f}`);
    }
  }
  const summary = lines.join(`
`);
  if (!isSubagent) {
    mkdirSync4(stagingDir, { recursive: true });
    const stageFile = join9(stagingDir, `precompact-${sessionId}.txt`);
    const tmpFile = stageFile + ".tmp";
    writeFileSync2(tmpFile, summary, "utf-8");
    try {
      unlinkSync2(stageFile);
    } catch {}
    try {
      renameSync2(tmpFile, stageFile);
    } catch {
      writeFileSync2(stageFile, summary, "utf-8");
    }
  }
  const highValue = uniqueItems.filter((item) => item.priority >= 8 && item.text.length > 30);
  storeCaptures(db, sessionId, highValue.map((item) => ({
    text: item.text,
    row: {
      content: `[${item.category}] ${item.text}`,
      tags: `proj:${project},precompact-save,${item.category},${new Date().toISOString().slice(0, 7)}`,
      memory_type: item.category,
      metadata: {
        project,
        type: item.category,
        importance_score: 1.5,
        source: "precompact",
        session_id: sessionId,
        extraction_method: "precompact_plugin",
        whole: true
      }
    }
  })), 5);
  cleanupOldStaging(stagingDir);
  return summary;
}
function cleanupOldStaging(stagingDir) {
  try {
    const files = readdirSync2(stagingDir).filter((f) => f.startsWith("precompact-") && f.endsWith(".txt")).map((f) => ({ name: f, path: join9(stagingDir, f), mtime: statSync3(join9(stagingDir, f)).mtimeMs })).sort((a, b) => b.mtime - a.mtime);
    const twoHoursAgo = Date.now() - 2 * 60 * 60 * 1000;
    for (const file of files) {
      if (file.mtime < twoHoursAgo) {
        try {
          unlinkSync2(file.path);
        } catch {}
      }
    }
  } catch {}
}

// src/hooks/session-end.ts
import { join as join10, basename as basename4, dirname as dirname4 } from "path";
import { randomUUID as randomUUID2 } from "crypto";
import { existsSync as existsSync7, mkdirSync as mkdirSync5, writeFileSync as writeFileSync3, unlinkSync as unlinkSync3, renameSync as renameSync3 } from "fs";
import { homedir as homedir8 } from "os";

// src/lib/patterns.ts
var SUMMARY_MARKERS = [
  "# Session Summary",
  "## Decisions Made",
  "## Errors & Fixes",
  "## Key Learnings",
  "## User Preferences",
  "## What Was Done",
  "## Sprint Handoff",
  "## User Requests",
  "## Files Modified"
];
function summaryFilter(text) {
  if (!text)
    return false;
  let count = 0;
  for (const marker of SUMMARY_MARKERS) {
    if (text.includes(marker)) {
      count++;
      if (count >= 2)
        return true;
    }
  }
  return false;
}
var MACRO_VERB_RE = /^[ \t]*\[M#([a-zA-Z_][a-zA-Z0-9_-]{0,31})(?::([123]))?\]\s+([^\n]{4,400})/;
var MACRO_TYPE_ALIASES = {
  dec: "decision",
  err: "gotcha",
  err_fix: "gotcha",
  fix: "gotcha",
  learn: "learning",
  pref: "preference",
  arch: "architecture"
};
var MACRO_TYPE_ALLOWLIST = new Set([
  "decision",
  "learning",
  "gotcha",
  "preference",
  "architecture",
  "pattern"
]);
var MACRO_IMPORTANCE = { "1": 1, "2": 1.5, "3": 2 };
function extractMacroVerbs(messages, maxCount = 20) {
  const seen = new Set;
  const out = [];
  for (const msg of messages) {
    if (msg.role !== "user")
      continue;
    const text = msg.content || "";
    if (!text || !text.includes("[M#"))
      continue;
    let inFence = false;
    for (const line of text.split(/\r?\n/)) {
      if (/^[ \t]*```/.test(line)) {
        inFence = !inFence;
        continue;
      }
      if (inFence)
        continue;
      const m = MACRO_VERB_RE.exec(line);
      if (!m)
        continue;
      let t = (m[1] || "").toLowerCase();
      t = MACRO_TYPE_ALIASES[t] || t;
      if (!MACRO_TYPE_ALLOWLIST.has(t))
        continue;
      const content = m[3].trim();
      const key = `${t}::${content.slice(0, 120)}`;
      if (seen.has(key))
        continue;
      seen.add(key);
      const role = msg.role === "user" || msg.role === "assistant" ? msg.role : "system";
      out.push({
        type: t,
        importance: MACRO_IMPORTANCE[m[2] || "1"] || 1,
        content,
        source: role
      });
      if (out.length >= maxCount)
        return out;
    }
  }
  return out;
}
function dedup(items, maxCount = 5) {
  const seen = new Set;
  const result = [];
  for (const item of [...items].reverse()) {
    const short = item.slice(0, 80);
    if (!seen.has(short) && result.length < maxCount) {
      result.unshift(item);
      seen.add(short);
    }
  }
  return result;
}

// src/hooks/session-end.ts
function getB12Base3() {
  return process.env.B12_DATA_DIR || join10(homedir8(), ".B12");
}
async function sessionEnd(messages, sessionId, project, cwd, db, modifiedFiles = [], isSubagent = false) {
  if (!messages.some((msg) => msg.content.trim()) || sessionForgotten(db.path, sessionId))
    return;
  const summaryDir = join10(getB12Base3(), "memory-summaries");
  const decisions = [];
  const errors = [];
  const learnings = [];
  const preferences = [];
  const architecture = [];
  const workflows = [];
  const fileConventions = [];
  const corrections = [];
  const extractedItems = [];
  const userRequests = [];
  const replies = [];
  for (const msg of messages) {
    if (msg.role === "user") {
      const text2 = scrubSecrets(msg.content.trim());
      if (text2 && text2.length > 5) {
        userRequests.push(text2.slice(0, 300));
      }
      continue;
    }
    if (msg.role !== "assistant")
      continue;
    const text = msg.content;
    if (!text || text.length < 50)
      continue;
    if (summaryFilter(text.slice(0, 2000)))
      continue;
    replies.push(text);
  }
  for (const statements of await extractStatements(replies)) {
    for (const ext of statements) {
      extractedItems.push(ext);
      switch (ext.category) {
        case "decision":
          decisions.push(ext.content);
          break;
        case "error":
          errors.push(ext.content);
          break;
        case "learning":
          learnings.push(ext.content);
          break;
        case "preference":
          preferences.push(ext.content);
          break;
        case "architecture":
          architecture.push(ext.content);
          break;
        case "workflow":
          workflows.push(ext.content);
          break;
        case "file_convention":
          fileConventions.push(ext.content);
          break;
        case "correction":
          corrections.push(ext.content);
          break;
      }
    }
  }
  if (sessionForgotten(db.path, sessionId))
    return;
  const summaryLines = [];
  summaryLines.push(`# Session Summary (${new Date().toISOString().slice(0, 10)})`);
  summaryLines.push(`Project: ${project} | Session: ${sessionId}`);
  summaryLines.push("");
  if (decisions.length > 0) {
    summaryLines.push("## Decisions Made");
    for (const d of dedup(decisions))
      summaryLines.push(`- ${d}`);
    summaryLines.push("");
  }
  if (errors.length > 0) {
    summaryLines.push("## Errors & Fixes");
    for (const e of dedup(errors))
      summaryLines.push(`- ${e}`);
    summaryLines.push("");
  }
  if (learnings.length > 0) {
    summaryLines.push("## Key Learnings");
    for (const l of dedup(learnings))
      summaryLines.push(`- ${l}`);
    summaryLines.push("");
  }
  if (preferences.length > 0) {
    summaryLines.push("## User Preferences");
    for (const p of dedup(preferences))
      summaryLines.push(`- ${p}`);
    summaryLines.push("");
  }
  if (architecture.length > 0) {
    summaryLines.push("## Architecture");
    for (const a of dedup(architecture))
      summaryLines.push(`- ${a}`);
    summaryLines.push("");
  }
  if (workflows.length > 0) {
    summaryLines.push("## Workflows");
    for (const w of dedup(workflows))
      summaryLines.push(`- ${w}`);
    summaryLines.push("");
  }
  if (fileConventions.length > 0) {
    summaryLines.push("## File Conventions");
    for (const f of dedup(fileConventions))
      summaryLines.push(`- ${f}`);
    summaryLines.push("");
  }
  if (corrections.length > 0) {
    summaryLines.push("## Corrections");
    for (const c of dedup(corrections))
      summaryLines.push(`- ${c}`);
    summaryLines.push("");
  }
  if (userRequests.length > 0) {
    summaryLines.push("## User Requests");
    for (const r of dedup(userRequests, 10))
      summaryLines.push(`- ${r}`);
    summaryLines.push("");
  }
  if (modifiedFiles.length > 0) {
    summaryLines.push("## Files Modified");
    for (const f of [...modifiedFiles].sort())
      summaryLines.push(`- ${f}`);
    summaryLines.push("");
  }
  const summary = summaryLines.join(`
`);
  if (!isSubagent) {
    const projectSummaryFile = join10(summaryDir, `${project}-latest.md`);
    atomicWrite2(projectSummaryFile, summary);
    const globalSummaryFile = join10(summaryDir, "global-latest.md");
    atomicWrite2(globalSummaryFile, summary.length > 2000 ? summary.slice(0, summary.lastIndexOf(`
`, 2000)) : summary);
    const handoffFile = join10(summaryDir, `${project}-handoff.md`);
    atomicWrite2(handoffFile, summary);
  }
  const topItems = extractedItems.filter((item) => item.score >= 6).reverse().sort((a, b) => b.score - a.score);
  storeCaptures(db, sessionId, topItems.map((item) => ({
    text: item.content,
    row: {
      content: `[${item.category}] ${item.content}`,
      tags: `proj:${project},session-end,${item.category},${new Date().toISOString().slice(0, 7)}`,
      memory_type: item.category,
      metadata: {
        type: item.category,
        source: "session_end",
        importance_score: item.score >= 8 ? 1.5 : 1,
        project,
        session_id: sessionId,
        extraction_method: "session_end_plugin",
        whole: true
      }
    }
  })), 20);
  const macroFlag = (process.env.B12_OPENCODE_MACRO_INGEST || "false").toLowerCase();
  if (["1", "true", "yes"].includes(macroFlag)) {
    storeCaptures(db, sessionId, extractMacroVerbs(messages).map((mv) => ({
      text: mv.content,
      row: {
        content: mv.content,
        tags: `proj:${project},${mv.type},extraction:macro_verbs,${new Date().toISOString().slice(0, 7)}`,
        memory_type: mv.type,
        metadata: {
          type: mv.type,
          source: "session_end",
          importance_score: mv.importance,
          project,
          session_id: sessionId,
          extraction_method: "macro_verbs",
          source_role: mv.source
        }
      }
    })), 20);
  }
}
function buildAtomicTempPath(filePath) {
  return join10(dirname4(filePath), `.${basename4(filePath)}.${process.pid}.${randomUUID2()}.tmp`);
}
function atomicWrite2(filePath, content) {
  const dir = dirname4(filePath);
  if (!existsSync7(dir))
    mkdirSync5(dir, { recursive: true });
  const tmpFile = buildAtomicTempPath(filePath);
  writeFileSync3(tmpFile, content, "utf-8");
  try {
    renameSync3(tmpFile, filePath);
  } catch (err) {
    try {
      unlinkSync3(tmpFile);
    } catch {}
    throw err;
  }
}

// src/lib/session-messages.ts
function unwrapMessages(response) {
  if (Array.isArray(response))
    return response;
  if (response && Array.isArray(response.data))
    return response.data;
  return [];
}
async function fetchSessionMessages(client, sessionId) {
  const rawMsgs = unwrapMessages(await client.session.messages({ path: { id: sessionId } }));
  const msgs = [];
  for (const m of rawMsgs) {
    const role = m.info.role;
    if (role !== "user" && role !== "assistant" && role !== "system")
      continue;
    if (role === "assistant" && m.info.summary === true)
      continue;
    const text = m.parts?.filter((p) => p.type === "text" && p.text && !p.synthetic).map((p) => p.text).join(`
`);
    if (text) {
      msgs.push({ role, content: text });
    }
  }
  return msgs;
}

// src/index.ts
var DISPOSE_LIMIT_MS = 1000;
var TITLE_PROMPT = /^\s*You are a title generator/;
var B12_BASE3 = process.env.B12_DATA_DIR || join11(homedir9(), ".B12");
var reported = new Set;
function logOnce(what, err) {
  if (reported.has(what))
    return;
  reported.add(what);
  logError(what, err);
}
function safe(name, hook) {
  return async (...args) => {
    try {
      await hook(...args);
    } catch (err) {
      logOnce(name, err);
    }
  };
}
var B12Plugin = async (ctx) => {
  const { client, directory } = ctx;
  const dbPath = getDbPath();
  let db = null;
  function tryOpenDatabase() {
    if (db)
      return db;
    try {
      if (!existsSync8(dbPath))
        throw new Error(`${dbPath} does not exist; the B12 MCP server creates it`);
      db = new B12Database(dbPath);
    } catch (err) {
      logOnce("store", err);
    }
    return db;
  }
  const projectName = basename5(directory);
  const states = new Map;
  const postToolQueues = new Map;
  const unfinished = new Set;
  async function enqueuePostTool(sessionId, task) {
    const key = sessionId || "default";
    const previous = postToolQueues.get(key) ?? Promise.resolve();
    const next = previous.catch(() => {
      return;
    }).then(task);
    postToolQueues.set(key, next);
    try {
      await next;
    } finally {
      if (postToolQueues.get(key) === next) {
        postToolQueues.delete(key);
      }
    }
  }
  async function topSession(id) {
    try {
      for (let top = id, depth = 0;; depth++) {
        const { data } = await client.session.get({ path: { id: top } });
        if (!data || depth > 20)
          throw new Error(`OpenCode does not know session ${top}`);
        if (!data.parentID)
          return top;
        top = data.parentID;
      }
    } catch (err) {
      logOnce("parent session", err);
      return id;
    }
  }
  async function getPluginState(openCodeSessionId) {
    const key = openCodeSessionId || "default";
    const currentDb = tryOpenDatabase();
    if (!states.has(key))
      states.set(key, createPluginState(key));
    const state = await states.get(key);
    state.db ??= currentDb;
    return state;
  }
  async function createPluginState(key) {
    const safeKey = key.replace(/[^a-zA-Z0-9_.-]/g, "_").slice(0, 96) || "default";
    const sessionId = key === "default" ? key : await topSession(key);
    const stagingDir = join11(B12_BASE3, "memory-staging", projectName, safeKey);
    const loaded = await loadWorkingMemory(stagingDir);
    const workingMemory = loaded?.session_id === sessionId ? loaded : createWorkingMemory(sessionId);
    return {
      db,
      workingMemory,
      sessionId,
      isSubagent: sessionId !== key,
      currentSessionId: key,
      stagingDir
    };
  }
  const afterTurn = safe("session end", async (sessionID) => {
    if (!sessionID)
      return;
    const state = await getPluginState(sessionID);
    if (!state.db)
      return;
    await sessionEnd(await fetchSessionMessages(client, sessionID), state.sessionId, projectName, directory, state.db, state.workingMemory.modified_files, state.isSubagent);
  });
  return {
    "experimental.chat.system.transform": safe("start text", async (input, output) => {
      if (!input.sessionID || TITLE_PROMPT.test(output.system[0] ?? ""))
        return;
      const state = await getPluginState(input.sessionID);
      if (!state.startText) {
        state.startText = sessionStart(projectName, state.sessionId, state.db, directory);
        deleteOldSessions(dirname5(state.stagingDir), basename5(state.stagingDir));
      }
      const text = await state.startText;
      if (output.system.length > 0)
        output.system[output.system.length - 1] += `

${text}`;
      else
        output.system.push(text);
    }),
    "chat.message": safe("prompt", async (input, output) => {
      const state = await getPluginState(input.sessionID);
      if (!state.db)
        return;
      const typed = output.parts.filter((p) => p.type === "text" && p.text && !p.synthetic);
      const userText = typed.map((p) => p.text).join(" ").trim();
      if (!shouldAttemptMessageRetrieval(userText))
        return;
      const memoryContext = await messageRetrieval(userText, projectName, state.db, exports_daemon, state.sessionId);
      if (!memoryContext)
        return;
      const last = output.parts[output.parts.length - 1];
      output.parts.push({
        id: `${last.id}b12`,
        sessionID: input.sessionID,
        messageID: last.messageID,
        type: "text",
        synthetic: true,
        text: memoryContext
      });
    }),
    "tool.execute.before": safe("tags", async (input, output) => {
      tagEnforce(input, output, projectName, "opencode");
    }),
    "tool.execute.after": safe("tool", async (input, output) => {
      await enqueuePostTool(input.sessionID, async () => {
        const state = await getPluginState(input.sessionID);
        if (!state.db || sessionForgotten(dbPath, state.sessionId))
          return;
        const result = await postTool({
          tool: input.tool,
          args: input.args
        }, {
          args: output
        }, {
          db: state.db,
          project: projectName,
          cwd: directory,
          sessionId: state.sessionId,
          workingMemory: state.workingMemory,
          stagingDir: state.stagingDir
        });
        state.workingMemory = result.workingMemory;
        if (result.surfaced) {
          output.output = output.output ? `${output.output}

${result.surfaced}` : result.surfaced;
          output.metadata = {
            ...typeof output.metadata === "object" && output.metadata ? output.metadata : {},
            b12SurfacedMemories: true
          };
        }
      });
    }),
    "experimental.session.compacting": safe("compaction", async (input, output) => {
      const state = await getPluginState(input.sessionID);
      if (!state.db)
        return;
      const msgs = await fetchSessionMessages(client, input.sessionID);
      const summary = await preCompact(msgs, state.sessionId, projectName, directory, state.db, state.workingMemory.modified_files, state.isSubagent);
      if (summary)
        output.context.push(summary);
    }),
    event: async (input) => {
      if (input.event.type !== "session.idle")
        return;
      const work = afterTurn(input.event.properties?.sessionID);
      unfinished.add(work);
      await work.finally(() => unfinished.delete(work));
    },
    dispose: safe("end", async () => {
      let timer;
      const late = new Promise((resolve) => {
        timer = setTimeout(() => resolve(true), DISPOSE_LIMIT_MS);
      });
      const isLate = await Promise.race([Promise.all(unfinished).then(() => false), late]);
      clearTimeout(timer);
      if (isLate)
        throw new Error(`OpenCode ended before the last turn was stored (waited ${DISPOSE_LIMIT_MS} ms)`);
      db?.close();
      db = null;
      states.clear();
    })
  };
};
var src_default = B12Plugin;
export {
  src_default as default,
  B12Plugin
};
