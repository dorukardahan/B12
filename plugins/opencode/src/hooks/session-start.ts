import { basename, dirname, join } from "path"
import { existsSync, readFileSync } from "fs"
import { homedir } from "os"
import { sessionForgotten, type B12Database } from "../lib/db.js"
import * as daemon from "../lib/daemon.js"
import { logError, runPython } from "../lib/python.js"
import { scrubSecrets } from "../lib/scrubber.js"

const CHAR_BUDGET = 6000

function b12Base(): string {
  return process.env.B12_DATA_DIR || join(homedir(), ".B12")
}

function b12HookDir(base: string): string {
  return process.env.B12_HOOK_DIR || join(base, "hooks")
}

/** The name of the project that a subfolder belongs to, as b12_parent_project in hooks/_b12_common.sh; "" at the top of one. */
function parentProject(directory: string): string {
  for (let dir = directory; dir && dir !== dirname(dir) && dir !== homedir(); dir = dirname(dir)) {
    if ([".git", "package.json", "Cargo.toml", "go.mod", "pyproject.toml"].some((mark) => existsSync(join(dir, mark)))) {
      return basename(dir) === basename(directory) ? "" : basename(dir)
    }
  }
  return ""
}

export async function sessionStart(
  project: string,
  sessionId: string,
  db: B12Database | null,
  directory: string = ""
): Promise<string> {
  const B12_BASE = b12Base()
  const B12_HOOK_DIR = b12HookDir(B12_BASE)
  daemon.startDaemon(join(homedir(), ".local", "b12-venv", "bin", "python3"), join(B12_HOOK_DIR, "scripts")).catch(() => {})

  const sections = [`## B12 Memory\nSession: ${sessionId}`]   // memory_forget needs the id
  let totalChars = sections[0].length

  const profilePath = join(B12_BASE, "user-profile.md")
  if (existsSync(profilePath)) try {
    const profile = scrubSecrets(readFileSync(profilePath, "utf-8").trim())
    if (profile && totalChars + profile.length < CHAR_BUDGET) {
      sections.push(`## User Profile\n${profile}`)
      totalChars += profile.length
    }
  } catch (err) {
    logError("profile", err)
  }

  const summaryDir = join(B12_BASE, "memory-summaries")
  const summaryFile = project
    ? join(summaryDir, `${project}-latest.md`)
    : null
  if (summaryFile && existsSync(summaryFile)) try {
    const summary = scrubSecrets(readFileSync(summaryFile, "utf-8").trim())
    const end = summary.length > 1500 ? summary.lastIndexOf("\n", 1500) : -1
    const clipped = summary.slice(0, end > 0 ? end : 1500)
    const section = `## Last Session Summary\n${clipped}`
    // As this plugin and Claude Code write it. Another setup can share the store, and memory_forget cleans only its own notes.
    const whose = /^(?:Project: .*\| Session|- \*\*Session\*\*): (\S+)/m.exec(summary)?.[1]
    const forgotten = db !== null && whose !== undefined && sessionForgotten(db.path, whose)
    if (clipped && !forgotten && totalChars + section.length < CHAR_BUDGET) {
      sections.push(section)
      totalChars += section.length
    }
  } catch (err) {
    logError("last summary", err)
  }

  if (db) try {
    const memories = (await runPython("start_memories.py", [db.path, project, parentProject(directory)], "", 2_000)).trim()
    const section = `## ${memories}`
    if (memories && totalChars + section.length < CHAR_BUDGET) {
      sections.push(section)
      totalChars += section.length
    }
  } catch (err) {
    logError("start list", err)
  }

  if (db) try {
    const text = db.getContentGuardrails().slice(0, 3).join("\n")
    if (text && totalChars + text.length < CHAR_BUDGET) {
      sections.push(`## Content Guardrails\n${text}`)
      totalChars += text.length
    }
  } catch (err) {
    logError("guardrails", err)
  }

  const feedbackDir = join(B12_BASE, "memory-staging")
  const feedbackFile = join(feedbackDir, "feedback.jsonl")
  if (existsSync(feedbackFile)) {
    try {
      const lines = readFileSync(feedbackFile, "utf-8")
        .split("\n")
        .filter((l) => l.trim())
        .slice(-20)
      const lowRated = lines
        .map((l) => { try { return JSON.parse(l) } catch { return null } })
        .filter((e): e is Record<string, unknown> & { rating: string } => e != null && e.rating === "-1")
        .slice(0, 3)
      if (lowRated.length > 0) {
        const text = lowRated
          .map((e) => `- ${scrubSecrets(String(e.query || "")).slice(0, 80)}: ${scrubSecrets(String(e.feedback || "low quality"))}`)
          .join("\n")
        if (totalChars + text.length < CHAR_BUDGET) {
          sections.push(`## Recent Feedback (Low Quality)\n${text}`)
          totalChars += text.length
        }
      }
    } catch {}
  }

  let result = sections.join("\n\n")
  if (result.length > CHAR_BUDGET) {
    result = result.slice(0, CHAR_BUDGET)
  }
  return result
}
