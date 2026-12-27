import { afterEach, expect, test } from "bun:test"
import { mkdtempSync, readFileSync, rmSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"
import { buildAtomicTempPath, extractModifiedFileTokens, sessionEnd } from "../src/hooks/session-end"

const tempDirs: string[] = []
process.env.B12_HOOK_DIR = join(import.meta.dir, "../../..")   // the scripts of this checkout

afterEach(() => {
  delete process.env.B12_DATA_DIR
  for (const dir of tempDirs.splice(0)) {
    rmSync(dir, { recursive: true, force: true })
  }
})

function makeBase(): string {
  const base = mkdtempSync(join(tmpdir(), "b12-opencode-session-end-"))
  tempDirs.push(base)
  process.env.B12_DATA_DIR = base
  return base
}

async function storedAfter(reply: string): Promise<string[]> {
  const base = makeBase()
  const stored: string[] = []
  const db = { store: (entry: { content: string }) => ({ id: stored.push(entry.content) }), storeEmbedding: () => {} }
  await sessionEnd([{ role: "assistant", content: reply }], "sess-whole", "demo", base, db as any)
  return stored
}

test("sessionEnd stores the whole sentence around a decision in the middle of a paragraph", async () => {
  const sentence = "After two failed benchmark runs on the small machine we decided to keep the parser in a worker thread, " +
    "which costs about four milliseconds per request but leaves the main loop free for the uploads that arrive in " +
    "bursts every morning, and it also lets us restart a stuck parser without dropping the open connections of the clients."
  expect(sentence.length).toBeGreaterThan(300)

  const stored = await storedAfter(`The parser tests are green. ${sentence} The upload page was not touched.`)

  expect(stored).toEqual([`[decision] ${sentence}`])
})

test("sessionEnd stores whole Turkish sentences", async () => {
  const sentence = "Yükleme sayfası yavaş kaldığı için önbelleği sunucuda tutmaya karar verdik, çünkü tarayıcı her açılışta onu siliyor."

  const stored = await storedAfter(`Testler geçti. ${sentence} Sayfanın görünümü değişmedi.`)

  expect(stored).toEqual([`[decision] ${sentence}`])
})

test("sessionEnd marks statements as whole and cuts no line of the global summary", async () => {
  const base = makeBase()
  const metadata: Record<string, unknown>[] = []
  const db = {
    store: (entry: { metadata: Record<string, unknown> }) => ({ id: metadata.push(entry.metadata) }),
    storeEmbedding: () => {},
  }
  const content = [1, 2, 3, 4, 5, 6, 7, 8].map((n) =>
    `Step ${n} of the import was slow. For step ${n} we decided to read the rows in blocks of ${n}000, because a single ` +
    `query held the lock on the table for longer than the page waits, and the users then saw an empty list instead of their files.`,
  ).join("\n\n")

  await sessionEnd(
    [...Array.from({ length: 10 }, (_, n) => ({ role: "user" as const, content: `${n} please look at the slow import `.repeat(8) })),
      { role: "assistant", content }],
    "sess-global", "demo", base, db as any,
  )

  expect(metadata.length).toBeGreaterThan(0)
  expect(metadata.every((m) => m.whole === true)).toBe(true)
  const read = (name: string) => readFileSync(join(base, "memory-summaries", name), "utf-8").split("\n")
  const project = read("demo-latest.md")
  const global = read("global-latest.md")
  expect(global.length).toBeLessThan(project.length)
  expect(global).toEqual(project.slice(0, global.length))
})

test("sessionEnd stores nothing when the extraction fails", async () => {
  const scripts = process.env.B12_HOOK_DIR
  process.env.B12_HOOK_DIR = "/nonexistent"
  try {
    expect(await storedAfter("We decided to keep the parser in a worker thread because the main loop was blocked.")).toEqual([])
  } finally {
    process.env.B12_HOOK_DIR = scripts
  }
})

test("sessionEnd extracts errors, learnings, decisions, and preferences", async () => {
  const base = makeBase()
  const stored: string[] = []
  const db = {
    store: (entry: { memory_type?: string; content: string }) => {
      stored.push(entry.memory_type || "")
      return { id: stored.length }
    },
    storeEmbedding: () => {},
  }

  await sessionEnd(
    [
      { role: "user", content: "fix the crash and document it" },
      {
        role: "assistant",
        content:
          "The error was caused by a null pointer in the migration runner. " +
          "We discovered that the runner silently crashes on undefined values. " +
          "We decided to add a validation layer. Always use TypeScript strict mode in this package.",
      },
    ],
    "sess-multi",
    "demo",
    base,
    db as any,
  )

  expect(stored).toContain("error")
  expect(stored).toContain("learning")
  expect(stored).toContain("decision")
  expect(stored).toContain("preference")
})

test("sessionEnd is a no-op when all messages are empty", async () => {
  const base = makeBase()
  let stores = 0
  const db = {
    store: () => {
      stores++
      return { id: 1 }
    },
    storeEmbedding: () => {},
  }

  await sessionEnd(
    [{ role: "user", content: "   " }, { role: "assistant", content: "" }],
    "sess-empty",
    "demo",
    base,
    db as any,
  )

  expect(stores).toBe(0)
})

test("sessionEnd file-token helpers ignore versions and keep temp paths unique", () => {
  const files = extractModifiedFileTokens(
    "updated src/index.ts and package.json while mentioning 10.27.0 and example.com",
  )

  expect(files).toEqual(["src/index.ts", "package.json"])
  expect(buildAtomicTempPath("/tmp/project-latest.md")).not.toBe(
    buildAtomicTempPath("/tmp/project-latest.md"),
  )
})
