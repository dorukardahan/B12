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
  { label: "openai", re: /\bsk-[A-Za-z0-9]{40,}\b/g },
  { label: "aws_access", re: /\b(?:AKIA|ASIA)[A-Z0-9]{16}\b/g },
  // aws_secret + generic capture the secret VALUE in their LAST group; the
  // keyword/prefix is kept and only the value is redacted (see VALUE_GROUP below).
  {
    label: "aws_secret",
    re: /aws[_\-]?secret[_\-]?(?:access[_\-]?)?key\s*[=:]\s*['"]?([A-Za-z0-9/+=]{40})['"]?/gi,
  },
  { label: "bearer", re: /\bBearer\s+[A-Za-z0-9_\-.]{20,}\b/gi },
  { label: "jwt", re: /\beyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b/g },
  { label: "google_api", re: /\bAIza[A-Za-z0-9_\-]{35}\b/g },
  { label: "stripe", re: /\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b/g },
  {
    // The body is matched with an UNROLLED, ReDoS-safe loop `(?:[^-]|-(?!----))*`
    // (consume any non-dash, or a dash not starting a `-----` run) and the END
    // marker is OPTIONAL. This diverges from the Python `[\s\S]*?` full-block on
    // purpose — it is strictly more robust for the OpenCode lifecycle-write path:
    //   • detects + redacts a BEGIN header even when the END line is missing or the
    //     body exceeds any fixed bound (so isSecret never misses an oversized /
    //     truncated key — it would otherwise slip the importance cap), and
    //   • is linear: a large malformed paste of many BEGIN headers with no END
    //     scrubs in ~2ms (an unbounded lazy `[\s\S]*?` stalled ~20s on ~1 MB), since
    //     the two branches are mutually exclusive (no catastrophic backtracking).
    // A complete block still redacts exactly (body stops at the END's `-----`).
    label: "pem_private_key",
    re: /-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----(?:[^-]|-(?!----))*(?:-----END (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----)?/g,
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
    // A password with any characters. See the Python module for what stays. `ı` and `İ`: see below.
    label: "generic",
    re: /(password|passwd|passphrase|parola|[şs][iıİ]fre)[a-zçğıİöşü]{0,3}[`*'"]{0,9}\s{0,40}[=:][\s`*'"]{0,40}(?!https?:\/\/|[$*&][a-z_]{1,60}(?=[;,.]{0,3}(?:[\s`'"]|$))|!(?:secret|vault|env|env_var|ref|sub|include|reference)\s|[^\s`'"]{0,200}[(){}<>[\]])(?=[^\s`'"]{0,200}(?:[0-9]|[!@#$%^&*+~?][^\s`'"]))([^\s`'"]{6,})/gi,
  },
  {
    // DB_PASSWORD, XAI_API_KEY, client_secret, SECRET_KEY.
    label: "generic",
    re: /((?:ap[iıİ]|access|pr[iıİ]vate|secret)[_\- ]?key|password|passwd|secret|token)(?![A-Za-z0-9ıİ_\-]{0,30}[_\-](?:path|f[iıİ]le|d[iıİ]r|folder|url|endpo[iıİ]nt|name|env|ref|type|model|vers[iıİ]on|at|exp[iıİ]res|exp[iıİ]ry)[`*'"]*\s*[=:])(?:[_\-][A-Za-z0-9ıİ_\-]{1,30})?[`*'"]{0,9}\s{0,40}[=:][\s`*'"]{0,40}(?=[A-Za-zıİ_\-+=/.]{0,200}[0-9])(?=[0-9_\-+=/.]{0,200}[A-Za-zıİ])([A-Za-z0-9ıİ_\-+=/.]{12,})['"]?/gi,
  },
  {
    // Leading boundary: Python's `\b` is Unicode-aware, but JS `\b` is ASCII-only
    // and would fail before the non-ASCII Turkish keyword `şifre`. A negative
    // lookbehind for an ASCII word char is the faithful equivalent — it matches at
    // string start / after whitespace / after punctuation for ASCII *and* `ş`.
    //
    // Turkish i: JS `/i` folds neither `İ` (U+0130) nor `ı` (U+0131) to ASCII `i`,
    // so `ŞİFRE`, `Şıfre` or a value with one of them would slip through (Python's
    // Unicode `re.IGNORECASE` folds both). The `[iıİ]` classes on the keywords and
    // `ıİ` in the value restore that coverage.
    label: "generic",
    re: /(?<![A-Za-z0-9_])(ap[iıİ][_\-]?key|password|passwd|secret|token|parola|ş[iıİ]fre|s[iıİ]fre|g[iıİ]zl[iıİ][_\- ]?anahtar)[`*'"]*\s*[=:][\s`*'"]*([A-Za-z0-9ıİ_\-+=/.]{12,})['"]?/gi,
  },
];

// Patterns whose LAST capture group is the secret VALUE. Mirrors the Python
// `_replace`: keep everything up to the value, redact only the value (the trailing
// quote, if any, is dropped — same as Python).
const VALUE_GROUP: Record<string, number> = { aws_secret: 1, generic: 2 };

function scrubDisabled(): boolean {
  const v =
    (typeof process !== "undefined" && process.env && process.env.B12_DISABLE_PII_SCRUB) || "";
  return ["1", "true", "yes"].includes(String(v).toLowerCase());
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
