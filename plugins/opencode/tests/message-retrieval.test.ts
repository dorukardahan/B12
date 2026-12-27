import { expect, test } from "bun:test"
import { mkdtempSync, rmSync, writeFileSync } from "fs"
import { tmpdir } from "os"
import { join } from "path"
import { messageRetrieval, shouldAttemptMessageRetrieval } from "../src/hooks/message-retrieval"

test("messageRetrieval skips greetings, slash commands, and exact short commands", async () => {
  let searches = 0
  const db = {
    search: () => {
      searches++
      return [{ id: 1, display: "[fact] should not appear", score: 0.9 }]
    },
    filterSearchResultsByTags: (rows: any[]) => rows,
    boostStrength: () => {},
    logFeedback: () => {},
  }

  expect(shouldAttemptMessageRetrieval("hi")).toBe(false)
  expect(shouldAttemptMessageRetrieval("/help")).toBe(false)
  expect(await messageRetrieval("ok", "demo", db as any)).toBe("")
  expect(searches).toBe(0)
})

test("messageRetrieval returns project-scoped memories for real prompts", async () => {
  let boosted: number[] = []
  const db = {
    search: () => [{ id: 2, display: "[lesson] proj:demo auth bug fix", score: 0.95 }],
    filterSearchResultsByTags: (rows: any[]) => rows,
    boostStrength: (ids: number[]) => {
      boosted = ids
    },
    logFeedback: () => {},
  }

  const context = await messageRetrieval("auth bug", "demo", db as any)

  expect(context).toContain("auth bug fix")
  expect(boosted).toEqual([2])
})

test("messageRetrieval filters semantic candidates after a larger project-aware pool", async () => {
  let requestedLimit = 0
  const semanticClient = {
    health: async () => ({ alive: true }),
    semanticSearch: async (_query: string, _dbPath: string, limit: number) => {
      requestedLimit = limit
      return [
        { id: 1, display: "[fact] proj:other auth memory 1", score: 0.99 },
        { id: 2, display: "[fact] proj:other auth memory 2", score: 0.98 },
        { id: 3, display: "[fact] proj:other auth memory 3", score: 0.97 },
        { id: 4, display: "[fact] proj:other auth memory 4", score: 0.96 },
        { id: 5, display: "[fact] proj:other auth memory 5", score: 0.95 },
        { id: 6, display: "[fact] proj:demo scoped auth memory", score: 0.94 },
      ].slice(0, limit)
    },
    rerank: async () => [],
  }
  const db = {
    search: () => [],
    filterSearchResultsByTags: (rows: any[]) =>
      rows.filter((row) => row.display.includes("proj:demo")),
    boostStrength: () => {},
    logFeedback: () => {},
  }

  const context = await messageRetrieval("auth memory", "demo", db as any, semanticClient)

  expect(requestedLimit).toBeGreaterThan(5)
  expect(context).toContain("scoped auth memory")
})

test("messageRetrieval shows what the keywords found when the daemon hangs, and cuts a pasted text", async () => {
  const hangs = () => new Promise<never>(() => {})
  let query = ""
  const db = {
    search: (options: { query: string }) => {
      query = options.query
      return [{ id: 1, display: "[fact] first", score: 0.9 }, { id: 2, display: "[fact] second", score: 0.8 }]
    },
    filterSearchResultsByTags: (rows: any[]) => rows,
    boostStrength: () => {},
    logFeedback: () => {},
  }
  const start = Date.now()

  const context = await messageRetrieval(
    Array.from({ length: 5000 }, (_, n) => `word${n}`).join(" "), "demo", db as any,
    { health: async () => ({ alive: true }), semanticSearch: hangs, rerank: hangs },
  )

  expect(Date.now() - start).toBeLessThan(1500)
  expect(context).toContain("first")
  expect(query.split(" ").length).toBeLessThanOrEqual(30)
})

test("messageRetrieval logs a search with the whole id of its session, and not at all without one", async () => {
  const logged: any[] = []
  const db = {
    search: () => [{ id: 1, display: "[fact] first", score: 0.9 }],
    filterSearchResultsByTags: (rows: any[]) => rows,
    boostStrength: () => {},
    logFeedback: (_dir: string, data: any) => logged.push(data),
  }
  const daemon = { health: async () => ({ alive: false }), semanticSearch: async () => [], rerank: async () => [] }

  await messageRetrieval("auth bug", "demo", db as any, daemon, null)
  await messageRetrieval("auth bug", "demo", db as any, daemon, "ses_0123456789abcdef")

  expect(logged.map((data) => data.session_id)).toEqual(["ses_0123456789abcdef"])
})

test("messageRetrieval keeps a pasted password out of the search and its log", async () => {
  const seen: unknown[] = []
  const db = {
    search: (options: unknown) => { seen.push(options); return [{ id: 1, display: "[fact] first", score: 0.9 }] },
    filterSearchResultsByTags: (rows: any[]) => rows,
    boostStrength: () => {},
    logFeedback: (_dir: string, data: unknown) => { seen.push(data) },
  }

  const prompt = "x".repeat(178) + " auth password: ZebraZebra77ZebraZebra88 fails"
  await messageRetrieval(prompt, "demo", db as any, { health: async () => ({ alive: false }), semanticSearch: async () => [], rerank: async () => [] }, "ses_1")

  expect(seen).toHaveLength(2)
  expect(JSON.stringify(seen)).not.toMatch(/ze/i)
  expect((seen[1] as any).keywords).toEndWith(",auth,password,fails")
})

test("messageRetrieval logs nothing when the session is forgotten while the daemon is asked", async () => {
  const base = mkdtempSync(join(tmpdir(), "b12-opencode-retrieval-"))
  let logged = 0
  const db = {
    path: join(base, "store.db"),
    search: () => [{ id: 1, display: "[fact] first", score: 0.9 }],
    filterSearchResultsByTags: (rows: any[]) => rows,
    boostStrength: () => {},
    logFeedback: () => { logged++ },
  }
  const daemon = {
    health: async () => { writeFileSync(join(base, "forgotten-sessions"), "ses_0123456789abcdef\n"); return { alive: false } },
    semanticSearch: async () => [], rerank: async () => [],
  }

  expect(await messageRetrieval("auth bug", "demo", db as any, daemon, "ses_0123456789abcdef")).toContain("first")
  expect(logged).toBe(0)
  rmSync(base, { recursive: true })
})
