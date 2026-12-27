const SUMMARY_MARKERS: readonly string[] = [
  '# Session Summary',
  '## Decisions Made',
  '## Errors & Fixes',
  '## Key Learnings',
  '## User Preferences',
  '## What Was Done',
  '## Sprint Handoff',
  '## User Requests',
  '## Files Modified',
];

export function summaryFilter(text: string): boolean {
  if (!text) return false;
  let count = 0;
  for (const marker of SUMMARY_MARKERS) {
    if (text.includes(marker)) {
      count++;
      if (count >= 2) return true;
    }
  }
  return false;
}

// ── OpenCode `[M#]` macro verbs ────────────────────────────
// Mirror of transcript_adapter.extract_macro_verbs (Python). Format:
// `[M#<type>] <content>` or `[M#<type>:<importance>] <content>`.
// Anchor to line start with horizontal whitespace only so quoted examples or
// template docs are not ingested as real user memories.
const MACRO_VERB_RE =
  /^[ \t]*\[M#([a-zA-Z_][a-zA-Z0-9_-]{0,31})(?::([123]))?\]\s+([^\n]{4,400})/

const MACRO_TYPE_ALIASES: Record<string, string> = {
  dec: "decision", err: "gotcha", err_fix: "gotcha", fix: "gotcha",
  learn: "learning", pref: "preference", arch: "architecture",
}
// Codex PR #50 round 2 P2: drop unknown types so memory_type stays
// canonical. Mirror of Python's _MACRO_TYPE_ALLOWLIST.
const MACRO_TYPE_ALLOWLIST = new Set([
  "decision", "learning", "gotcha", "preference", "architecture", "pattern",
])
const MACRO_IMPORTANCE: Record<string, number> = { "1": 1.0, "2": 1.5, "3": 2.0 }

export interface MacroVerb {
  type: string
  importance: number
  content: string
  source: "user" | "assistant" | "system"
}

export function extractMacroVerbs(
  messages: { role: string; content: string }[],
  maxCount: number = 20,
): MacroVerb[] {
  const seen = new Set<string>()
  const out: MacroVerb[] = []
  for (const msg of messages) {
    if (msg.role !== "user") continue
    const text = msg.content || ""
    if (!text || !text.includes("[M#")) continue
    let inFence = false
    for (const line of text.split(/\r?\n/)) {
      if (/^[ \t]*```/.test(line)) {
        inFence = !inFence
        continue
      }
      if (inFence) continue
      const m = MACRO_VERB_RE.exec(line)
      if (!m) continue
      let t = (m[1] || "").toLowerCase()
      t = MACRO_TYPE_ALIASES[t] || t
      if (!MACRO_TYPE_ALLOWLIST.has(t)) continue
      const content = m[3].trim()
      const key = `${t}::${content.slice(0, 120)}`
      if (seen.has(key)) continue
      seen.add(key)
      const role = msg.role === "user" || msg.role === "assistant"
        ? (msg.role as "user" | "assistant") : "system"
      out.push({
        type: t,
        importance: MACRO_IMPORTANCE[m[2] || "1"] || 1.0,
        content,
        source: role,
      })
      if (out.length >= maxCount) return out
    }
  }
  return out
}

/** The latest `maxCount` different items, in the order of the session. */
export function dedup(items: string[], maxCount: number = 5): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const item of [...items].reverse()) {
    const short = item.slice(0, 80);
    if (!seen.has(short) && result.length < maxCount) {
      result.unshift(item);
      seen.add(short);
    }
  }
  return result;
}
