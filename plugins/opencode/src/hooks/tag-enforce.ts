import { join, basename } from "path"
import { homedir } from "os"
import type { B12Database } from "../lib/db.js"

const B12_BASE = process.env.B12_DATA_DIR || join(homedir(), ".B12")

interface TagEnforceInput {
  tool: string
  args?: Record<string, unknown>
}

interface TagEnforceOutput {
  args: Record<string, unknown>
}

export function tagEnforce(
  input: TagEnforceInput,
  output: TagEnforceOutput,
  project: string,
  setupContext: string
): void {
  if (input.tool !== "B12_memory_store" && input.tool !== "mcp__B12__memory_store") return

  const args = output.args
  let metadataRaw = args.metadata as Record<string, unknown> | undefined
  if (typeof metadataRaw === "string") {   // the server takes it as JSON text too
    try { metadataRaw = JSON.parse(metadataRaw) } catch {}
  }
  const metadata =
    metadataRaw && typeof metadataRaw === "object" && !Array.isArray(metadataRaw)
      ? { ...metadataRaw }
      : {}

  let tags: string[] = []
  const metadataTags = metadata.tags
  if (typeof metadataTags === "string") {
    tags = metadataTags.split(",").map((t: string) => t.trim()).filter(Boolean)
  } else if (Array.isArray(metadataTags)) {
    tags = metadataTags.map(String).map((t) => t.trim()).filter(Boolean)
  } else if (typeof args.tags === "string") {
    tags = args.tags.split(",").map((t: string) => t.trim()).filter(Boolean)
  } else if (Array.isArray(args.tags)) {
    tags = (args.tags as unknown[]).map(String).map((t) => t.trim()).filter(Boolean)
  }

  let hasProj = tags.some((t) => t.startsWith("proj:"))
  let hasUser = tags.some((t) => t.startsWith("user:"))

  if (!hasProj && project) {
    tags.push(`proj:${project}`)
    hasProj = true
  }

  if (!hasUser) {
    if (setupContext) {
      tags.push(`user:${setupContext}`)
    } else {
      tags.push("user:universal")
    }
    hasUser = true
  }

  metadata.tags = tags
  // Changed in place: OpenCode calls the tool with the object it passed, whatever output.args holds afterwards.
  args.metadata = metadata
  if (input.tool === "mcp__B12__memory_store") {
    delete args.tags
  } else {
    args.tags = tags.join(",")
  }
}
