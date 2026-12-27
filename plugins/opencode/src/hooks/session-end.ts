import { join, basename, dirname } from "path"
import { randomUUID } from "node:crypto"
import { existsSync, mkdirSync, writeFileSync, readdirSync, statSync, unlinkSync, renameSync } from "fs"
import { homedir } from "os"
import { isBusy, isRefusedAsForgotten, sessionForgotten, type B12Database } from "../lib/db.js"
import { extractMacroVerbs, summaryFilter, dedup } from "../lib/patterns.js"
import { extractStatements, type Statement } from "../lib/statements.js"
import { logError } from "../lib/python.js"
import { scrubSecrets } from "../lib/scrubber.js"

function getB12Base(): string {
  return process.env.B12_DATA_DIR || join(homedir(), ".B12")
}

interface SessionMessage {
  role: "user" | "assistant" | "system"
  content: string
}

const FILE_TOKEN_RE =
  /(?:^|\s)(\.{0,2}\/[\w./-]+\.\w{1,10}|[\w./-]+\/[\w./-]+\.\w{1,10}|[\w.-]+\.(?:py|ts|tsx|js|jsx|json|md|toml|yaml|yml|sql|html|css|scss|sh|zsh|bash|txt))(?:\s|$)/g

export function extractModifiedFileTokens(text: string): string[] {
  const out: string[] = []
  let match: RegExpExecArray | null
  // The time of a match grows with the square of the length of a word.
  text = text.split(/\s+/).filter((word) => word.length <= 300).join(" ")
  FILE_TOKEN_RE.lastIndex = 0
  while ((match = FILE_TOKEN_RE.exec(text)) !== null) {
    const token = match[1].trim()
    if (/^\d+(?:\.\d+)+$/.test(token)) continue
    if (/^[\w.-]+\.(?:com|org|net|io|ai|dev)$/i.test(token)) continue
    out.push(token)
  }
  return out
}

export async function sessionEnd(
  messages: SessionMessage[],
  sessionId: string,
  project: string,
  cwd: string,
  db: B12Database
): Promise<void> {
  if (!messages.some((msg) => msg.content.trim()) || sessionForgotten(db.path, sessionId)) return

  const summaryDir = join(getB12Base(), "memory-summaries")
  mkdirSync(summaryDir, { recursive: true })

  const decisions: string[] = []
  const errors: string[] = []
  const learnings: string[] = []
  const preferences: string[] = []
  const architecture: string[] = []
  const workflows: string[] = []
  const fileConventions: string[] = []
  const corrections: string[] = []
  const extractedItems: Statement[] = []
  const userRequests: string[] = []
  const filesModified: string[] = []
  const replies: string[] = []

  for (const msg of messages) {
    if (msg.role === "user") {
      const text = scrubSecrets(msg.content.trim())   // before the cut: half a key looks like no key any more
      if (text && text.length > 5) {
        userRequests.push(text.slice(0, 300))
      }
      continue
    }

    if (msg.role !== "assistant") continue
    const text = msg.content
    if (!text || text.length < 50) continue
    if (summaryFilter(text.slice(0, 2000))) continue

    replies.push(text)
    filesModified.push(...extractModifiedFileTokens(text))
  }

  const mapped: Record<string, { category: string; score: number }> = {
    implicit_decision: { category: "decision", score: 8 },
    tool_pref: { category: "preference", score: 9 },
  }
  for (const statements of await extractStatements(replies)) {
    for (const ext of statements) {
      const item = { ...ext, ...mapped[ext.category] }
      extractedItems.push(item)

      switch (item.category) {
        case "decision":
          decisions.push(ext.content)
          break
        case "error":
          errors.push(ext.content)
          break
        case "learning":
          learnings.push(ext.content)
          break
        case "preference":
          preferences.push(ext.content)
          break
        case "architecture":
          architecture.push(ext.content)
          break
        case "workflow":
          workflows.push(ext.content)
          break
        case "file_convention":
          fileConventions.push(ext.content)
          break
        case "correction":
          corrections.push(ext.content)
          break
      }
    }
  }

  if (sessionForgotten(db.path, sessionId)) return   // meanwhile: Python may have taken seconds

  const summaryLines: string[] = []
  summaryLines.push(`# Session Summary (${new Date().toISOString().slice(0, 10)})`)
  summaryLines.push(`Project: ${project} | Session: ${sessionId}`)
  summaryLines.push("")

  if (decisions.length > 0) {
    summaryLines.push("## Decisions Made")
    for (const d of dedup(decisions)) summaryLines.push(`- ${d}`)
    summaryLines.push("")
  }

  if (errors.length > 0) {
    summaryLines.push("## Errors & Fixes")
    for (const e of dedup(errors)) summaryLines.push(`- ${e}`)
    summaryLines.push("")
  }

  if (learnings.length > 0) {
    summaryLines.push("## Key Learnings")
    for (const l of dedup(learnings)) summaryLines.push(`- ${l}`)
    summaryLines.push("")
  }

  if (preferences.length > 0) {
    summaryLines.push("## User Preferences")
    for (const p of dedup(preferences)) summaryLines.push(`- ${p}`)
    summaryLines.push("")
  }

  if (architecture.length > 0) {
    summaryLines.push("## Architecture")
    for (const a of dedup(architecture)) summaryLines.push(`- ${a}`)
    summaryLines.push("")
  }

  if (workflows.length > 0) {
    summaryLines.push("## Workflows")
    for (const w of dedup(workflows)) summaryLines.push(`- ${w}`)
    summaryLines.push("")
  }

  if (fileConventions.length > 0) {
    summaryLines.push("## File Conventions")
    for (const f of dedup(fileConventions)) summaryLines.push(`- ${f}`)
    summaryLines.push("")
  }

  if (corrections.length > 0) {
    summaryLines.push("## Corrections")
    for (const c of dedup(corrections)) summaryLines.push(`- ${c}`)
    summaryLines.push("")
  }

  if (userRequests.length > 0) {
    summaryLines.push("## User Requests")
    for (const r of dedup(userRequests, 10)) summaryLines.push(`- ${r}`)
    summaryLines.push("")
  }

  if (filesModified.length > 0) {
    const unique = [...new Set(filesModified)].sort().slice(0, 30)
    summaryLines.push("## Files Modified")
    for (const f of unique) summaryLines.push(`- ${f}`)
    summaryLines.push("")
  }

  const summary = summaryLines.join("\n")

  const projectSummaryFile = join(summaryDir, `${project}-latest.md`)
  atomicWrite(projectSummaryFile, summary)

  const globalSummaryFile = join(summaryDir, "global-latest.md")
  atomicWrite(globalSummaryFile, summary.length > 2000 ? summary.slice(0, summary.lastIndexOf("\n", 2000)) : summary)

  const handoffFile = join(summaryDir, `${project}-handoff.md`)
  atomicWrite(handoffFile, summary)

  // The latest first among those of equal weight: the sort keeps their order.
  const topItems = extractedItems
    .filter((item) => item.score >= 6)
    .reverse()
    .sort((a, b) => b.score - a.score)
    .slice(0, 20)

  for (const item of topItems) {
    const prefixed = `[${item.category}] ${item.content}`
    try {
      db.store({
        content: prefixed,
        tags: `proj:${project},session-end,${item.category},${new Date().toISOString().slice(0, 7)}`,
        memory_type: item.category,
        keepExisting: true,
        metadata: {
          type: item.category,
          source: "session_end",
          importance_score: item.score >= 8 ? 1.5 : 1.0,
          project,
          session_id: sessionId,
          extraction_method: "session_end_plugin",
          whole: true,
        },
      })
    } catch (err) {
      if (isRefusedAsForgotten(err)) break
      logError("store", err)
      if (isBusy(err)) break   // the next ones would wait as long; the next turn stores them all
    }
  }

  // OpenCode `[M#]` macro verbs (Codex review PR #50). Gated on
  // B12_OPENCODE_MACRO_INGEST=true so default behavior is unchanged.
  // User-typed `[M#decision] ...` lines bypass the regex pipeline.
  const macroFlag = (process.env.B12_OPENCODE_MACRO_INGEST || "false").toLowerCase()
  if (["1", "true", "yes"].includes(macroFlag)) {
    const macros = extractMacroVerbs(messages)
    for (const mv of macros) {
      try {
        db.store({
          content: mv.content,
          tags: `proj:${project},${mv.type},extraction:macro_verbs,${new Date().toISOString().slice(0, 7)}`,
          memory_type: mv.type,
          keepExisting: true,
          metadata: {
            type: mv.type,
            source: "session_end",
            importance_score: mv.importance,
            project,
            session_id: sessionId,
            extraction_method: "macro_verbs",
            source_role: mv.source,
          },
        })
      } catch {}
    }
  }
}

export function buildAtomicTempPath(filePath: string): string {
  return join(dirname(filePath), `.${basename(filePath)}.${process.pid}.${randomUUID()}.tmp`)
}

export function atomicWrite(filePath: string, content: string): void {
  const dir = dirname(filePath)
  if (!existsSync(dir)) mkdirSync(dir, { recursive: true })
  const tmpFile = buildAtomicTempPath(filePath)
  writeFileSync(tmpFile, content, "utf-8")
  try {
    renameSync(tmpFile, filePath)
  } catch (err) {
    try { unlinkSync(tmpFile) } catch {}
    throw err
  }
}
