import { join, basename, relative, isAbsolute } from "path"
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "fs"
import { homedir } from "os"
import { B12Database, computeContentHash } from "../lib/db.js"
import { scrubSecrets } from "../lib/scrubber.js"
import {
  type WorkingMemory,
  createWorkingMemory,
  addActiveFile,
  addModifiedFile,
  addSearchPattern,
  saveWorkingMemory,
  appendFeedback,
} from "../lib/state.js"

function getB12Base(): string {
  return process.env.B12_DATA_DIR || join(homedir(), ".B12")
}

function projectRelativePath(filePath: string, cwd: string): string {
  if (!filePath) return ""
  if (!isAbsolute(filePath)) return filePath
  const rel = relative(cwd, filePath)
  if (!rel || rel.startsWith("..") || isAbsolute(rel)) return filePath
  return rel
}

interface ToolInput {
  tool: string
  args: Record<string, unknown>
}

interface ToolOutput {
  args: Record<string, unknown>
  result?: string
}

interface PostToolDeps {
  db: B12Database
  project: string
  cwd: string
  sessionId: string
  workingMemory: WorkingMemory
  stagingDir?: string
}

export async function postTool(
  input: ToolInput,
  output: ToolOutput,
  deps: PostToolDeps
): Promise<{ workingMemory: WorkingMemory; surfaced?: string }> {
  const { db, project, cwd, sessionId, workingMemory } = deps
  const toolName = input.tool
  const result = { workingMemory, surfaced: undefined as string | undefined }

  if (
    toolName === "B12_memory_store" ||
    toolName === "mcp__B12__memory_store" ||
    toolName === "B12_memory_search" ||
    toolName === "mcp__B12__memory_search" ||
    toolName === "B12_memory_update" ||
    toolName === "mcp__B12__memory_update"
  ) {
    return result
  }

  let entity = ""
  let entityType: "file" | "modified" | "search" = "file"

  if (toolName === "read" || toolName === "edit" || toolName === "write") {
    const fp = (input.args.filePath as string) || (output.args.filePath as string) || ""
    if (fp) {
      entity = projectRelativePath(fp, cwd)
      if (toolName === "edit" || toolName === "write") {
        entityType = "modified"
      }
    }
  } else if (toolName === "glob" || toolName === "grep") {
    const pattern = (input.args.pattern as string) || ""
    if (pattern) {
      entity = scrubSecrets(pattern).slice(0, 80)
      entityType = "search"
    }
  }

  if (toolName === "apply_patch") {   // GPT models edit with this tool; the files stand in its result
    const files = (output.args.metadata as { files?: Array<{ filePath: string; movePath?: string }> })?.files ?? []
    for (const file of files) {
      entity = projectRelativePath(file.movePath || file.filePath, cwd)
      entityType = "modified"
      result.workingMemory = addActiveFile(addModifiedFile(result.workingMemory, entity), entity)
    }
  }

  if (entity) {
    if (entityType === "modified") {
      result.workingMemory = addModifiedFile(result.workingMemory, entity)
      result.workingMemory = addActiveFile(result.workingMemory, entity)
    } else if (entityType === "file") {
      result.workingMemory = addActiveFile(result.workingMemory, entity)
    } else if (entityType === "search") {
      result.workingMemory = addSearchPattern(result.workingMemory, entity)
    }

    const stagingDir = deps.stagingDir || join(getB12Base(), "memory-staging")
    await saveWorkingMemory(stagingDir, result.workingMemory)
  }

  if (toolName === "read" || toolName === "edit") {
    const filePath = (input.args.filePath as string) || (output.args.filePath as string) || ""
    if (filePath) {
      const memResults = db.search({
        query: basename(filePath),
        tags: [`proj:${project}`],
        limit: 3,
      })
      if (memResults.length > 0) {
        result.surfaced = memResults
          .map((m) => m.display)
          .join("\n")
      }
    }
  }

  if (toolName === "bash") {
    const cmdOutput = output.result || ""
    const errorIndicators = [
      "error", "failed", "exception", "traceback",
      "errno", "permission denied", "not found",
      "command not found", "hata", "başarısız",
    ]
    const hasError = errorIndicators.some((ind) =>
      cmdOutput.toLowerCase().includes(ind)
    )
    if (hasError) {
      const errorMemories = db.search({
        query: cmdOutput.slice(0, 200),
        mode: "hybrid",
        tags: [`proj:${project}`],
        limit: 3,
      })
      if (errorMemories.length > 0) {
        const surfaceText = errorMemories
          .map((m) => m.display)
          .join("\n")
        result.surfaced = result.surfaced
          ? `${result.surfaced}\n\n## Related Error Memories\n${surfaceText}`
          : `## Related Error Memories\n${surfaceText}`
      }
    }
  }

  try {
    const stagingDir = deps.stagingDir || join(getB12Base(), "memory-staging")
    await appendFeedback(stagingDir, {
      timestamp: Math.floor(Date.now() / 1000),
      session_id: sessionId,
      type: "tool_usage",
      data: { tool: toolName, entity, entityType },
    })
  } catch {}

  return result
}
