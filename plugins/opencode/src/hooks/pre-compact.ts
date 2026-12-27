import { join } from "path"
import { existsSync, mkdirSync, writeFileSync, readdirSync, statSync, unlinkSync, renameSync } from "fs"
import { homedir } from "os"
import { isBusy, isRefusedAsForgotten, sessionForgotten, type B12Database } from "../lib/db.js"
import { extractStatements } from "../lib/statements.js"
import { logError } from "../lib/python.js"
import { scrubSecrets } from "../lib/scrubber.js"

const CHAR_BUDGET = 8000

function getB12Base(): string {
  return process.env.B12_DATA_DIR || join(homedir(), ".B12")
}

const PRIORITY_WEIGHTS: Record<string, number> = {
  decision: 10,
  preference: 10,
  error: 9,
  correction: 9,
  blocker: 9,
  learning: 8,
  tool_pref: 8,
  implicit_decision: 7,
  architecture: 7,
  workflow: 6,
  file_convention: 6,
  reasoning: 6,
  content: 6,
  infrastructure: 5,
}

interface ScoredItem {
  priority: number
  category: string
  text: string
}

export async function preCompact(
  messages: Array<{ role: string; content: string }>,
  sessionId: string,
  project: string,
  cwd: string,
  db: B12Database,
  modifiedFiles: string[] = [],
): Promise<string> {
  if (sessionForgotten(db.path, sessionId)) return ""

  const stagingDir = join(getB12Base(), "memory-staging")
  mkdirSync(stagingDir, { recursive: true })

  const scoredItems: ScoredItem[] = []
  const userMessages: string[] = []
  const replies: string[] = []
  const filesModified = new Set<string>()
  for (const file of modifiedFiles) {
    if (file && file.trim()) filesModified.add(file.trim())
  }

  for (const msg of messages) {
    if (msg.role === "user") {
      const text = scrubSecrets(msg.content.trim())
      if (text) userMessages.push(text.slice(0, 300))
    } else if (msg.role === "assistant") {
      const text = msg.content.trim()
      if (text.length >= 100) replies.push(text)
    }
  }

  for (const ext of (await extractStatements(replies)).flat()) {
    const priority = Math.max(ext.score, PRIORITY_WEIGHTS[ext.category] ?? 2)
    scoredItems.push({ priority, category: ext.category, text: ext.content })
  }

  if (sessionForgotten(db.path, sessionId)) return ""   // meanwhile: Python may have taken seconds

  // The latest first among those of equal weight: the sort keeps their order.
  scoredItems.reverse().sort((a, b) => b.priority - a.priority)

  const seen = new Set<string>()
  const uniqueItems: ScoredItem[] = []
  for (const item of scoredItems) {
    const key = item.text.slice(0, 80)
    if (!seen.has(key)) {
      uniqueItems.push(item)
      seen.add(key)
    }
  }

  const lines: string[] = []
  lines.push(`Project: ${project}`)
  lines.push(`Session: ${sessionId}`)
  lines.push(`User messages: ${userMessages.length}`)
  lines.push("")
  lines.push("USER REQUESTS:")
  for (const msg of userMessages.slice(-10)) {
    lines.push(`  - ${msg.slice(0, 200)}`)
  }
  lines.push("")

  let charUsed = lines.join("\n").length
  lines.push("RECENT WORK:")
  for (const item of uniqueItems) {
    const entry = `  [${item.category}] ${item.text}`
    if (charUsed + entry.length > CHAR_BUDGET) break
    lines.push(entry)
    charUsed += entry.length
  }
  lines.push("")

  if (filesModified.size > 0) {
    lines.push("FILES MODIFIED:")
    for (const f of [...filesModified].sort().slice(0, 20)) {
      lines.push(`  - ${f}`)
    }
  }

  const summary = lines.join("\n")

  const stageFile = join(stagingDir, `precompact-${sessionId}.txt`)
  const tmpFile = stageFile + ".tmp"
  writeFileSync(tmpFile, summary, "utf-8")
  try { unlinkSync(stageFile) } catch {}
  try { renameSync(tmpFile, stageFile) } catch {
    writeFileSync(stageFile, summary, "utf-8")
  }

  const highValue = uniqueItems
    .filter((item) => item.priority >= 8 && item.text.length > 30)
    .slice(0, 5)

  if (highValue.length > 0) {
    await storeHighValue(highValue, project, sessionId, db)
  }

  cleanupOldStaging(stagingDir)

  return summary
}

async function storeHighValue(
  items: ScoredItem[],
  project: string,
  sessionId: string,
  db: B12Database
): Promise<void> {
  for (const item of items) {
    try {
      db.store({
        content: `[${item.category}] ${item.text}`,
        tags: `proj:${project},precompact-save,${item.category},${new Date().toISOString().slice(0, 7)}`,
        memory_type: item.category,
        keepExisting: true,
        metadata: {
          project,
          type: item.category,
          importance_score: 1.5,
          source: "precompact",
          session_id: sessionId,
          extraction_method: "precompact_plugin",
          whole: true,
        },
      })
    } catch (err) {
      if (isRefusedAsForgotten(err)) break
      logError("store", err)
      if (isBusy(err)) break   // the next ones would wait as long; the next turn stores them all
    }
  }
}

function cleanupOldStaging(stagingDir: string): void {
  try {
    const files = readdirSync(stagingDir)
      .filter((f) => f.startsWith("precompact-") && f.endsWith(".txt"))
      .map((f) => ({ name: f, path: join(stagingDir, f), mtime: statSync(join(stagingDir, f)).mtimeMs }))
      .sort((a, b) => b.mtime - a.mtime)

    const twoHoursAgo = Date.now() - 2 * 60 * 60 * 1000
    for (const file of files) {
      if (file.mtime < twoHoursAgo) {
        try { unlinkSync(file.path) } catch {}
      }
    }
  } catch {}
}
