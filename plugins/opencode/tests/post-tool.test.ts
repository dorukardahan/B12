import { afterEach, expect, test } from "bun:test"
import { mkdtempSync, readFileSync, rmSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"
import { postTool } from "../src/hooks/post-tool"
import { createWorkingMemory } from "../src/lib/state"

const tempDirs: string[] = []

afterEach(() => {
  delete process.env.B12_DATA_DIR
  for (const dir of tempDirs.splice(0)) {
    rmSync(dir, { recursive: true, force: true })
  }
})

function makeBase(): string {
  const base = mkdtempSync(join(tmpdir(), "b12-opencode-post-tool-"))
  tempDirs.push(base)
  process.env.B12_DATA_DIR = base
  return base
}

function deps(base: string, dbOverride?: any) {
  return {
    db: dbOverride ?? { search: () => [] },
    project: "demo",
    cwd: base,
    sessionId: "sess-post-tool",
    workingMemory: createWorkingMemory("sess-post-tool"),
    stagingDir: join(base, "memory-staging", "demo", "sess-post-tool"),
  }
}

test("postTool short-circuits B12 memory MCP tools", async () => {
  const base = makeBase()
  let searches = 0
  const d = deps(base, {
    search: () => {
      searches++
      return []
    },
  })

  for (const tool of [
    "B12_memory_store",
    "mcp__B12__memory_store",
    "B12_memory_search",
    "mcp__B12__memory_search",
    "B12_memory_update",
    "mcp__B12__memory_update",
  ]) {
    const result = await postTool(
      { tool, args: { content: "x" } },
      { args: {}, result: "ok" },
      d,
    )
    expect(result.workingMemory.active_files).toEqual([])
    expect(result.workingMemory.modified_files).toEqual([])
  }
  expect(searches).toBe(0)
})

test("postTool records glob/grep patterns as bounded search patterns", async () => {
  const base = makeBase()
  const longPattern = "a".repeat(200)
  const result = await postTool(
    { tool: "glob", args: { pattern: longPattern } },
    { args: {} },
    deps(base),
  )

  expect(result.workingMemory.search_patterns).toHaveLength(1)
  expect(result.workingMemory.search_patterns[0]).toHaveLength(80)
})

test("postTool surfaces related memories on read of a known file", async () => {
  const base = makeBase()
  const d = deps(base, {
    search: () => [{ id: 1, display: "[decision] use sqlite for local index", score: 0.9 }],
  })

  const result = await postTool(
    { tool: "read", args: { filePath: join(base, "src/router.ts") } },
    { args: {} },
    d,
  )

  expect(result.workingMemory.active_files).toEqual(["src/router.ts"])
  expect(result.surfaced).toBe("## From B12: memories about router.ts (not part of the file)\n[decision] use sqlite for local index")
})

test("postTool stores nothing from file contents and command output", async () => {
  const base = makeBase()
  let stores = 0
  let d = deps(base, { search: () => [], store: () => ({ id: ++stores }) })
  const text = "We decided to keep the parser in a worker thread because the main loop was blocked."

  for (let i = 0; i < 30; i++) {
    const tool = i % 2 ? "bash" : "write"
    d = { ...d, ...(await postTool({ tool, args: { content: text } }, { args: {}, result: text }, d)) }
  }

  expect(stores).toBe(0)
})

test("postTool records the files of a patch, and keeps every line of the usage log", async () => {
  const base = makeBase()
  const d = deps(base)
  const metadata = { files: [{ filePath: join(base, "a.ts") }, { filePath: join(base, "b.ts"), movePath: join(base, "c.ts") }] }

  const first = await postTool({ tool: "apply_patch", args: { patchText: "..." } }, { args: { metadata }, result: "Success" }, d)
  await postTool({ tool: "bash", args: {} }, { args: {}, result: "ok" }, d)

  expect(first.workingMemory.modified_files).toEqual(["c.ts", "a.ts"])
  expect(JSON.parse(readFileSync(join(d.stagingDir, "working-memory.json"), "utf-8")).modified_files).toEqual(["c.ts", "a.ts"])
  const log = readFileSync(join(d.stagingDir, "feedback.jsonl"), "utf-8").trim().split("\n").map((line) => JSON.parse(line).data.tool)
  expect(log).toEqual(["apply_patch", "bash"])
})

test("postTool leaves no piece of a pasted password in a search pattern", async () => {
  const base = makeBase()
  const d = deps(base)

  await postTool({ tool: "grep", args: { pattern: "x".repeat(60) + " password=ZebraZebra77ZebraZebra88" } }, { args: {} }, d)

  for (const name of ["working-memory.json", "feedback.jsonl"]) {
    const text = readFileSync(join(d.stagingDir, name), "utf-8")
    expect(text).toContain("xxx")
    expect(text).not.toContain("Ze")
  }
})

test("postTool adds nothing to the output of a command, also when it names an error", async () => {
  const base = makeBase()
  const d = deps(base, { search: () => [{ id: 1, display: "[decision] about errors", score: 0.9 }] })

  const result = await postTool({ tool: "bash", args: {} }, { args: { output: "error: migration failed" } }, d)

  expect(result.surfaced).toBeUndefined()
})
