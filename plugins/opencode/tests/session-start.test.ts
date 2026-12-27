import { afterEach, expect, test } from "bun:test"
import { Database } from "bun:sqlite"
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "fs"
import { dirname, join } from "path"
import { tmpdir } from "os"
import { sessionStart } from "../src/hooks/session-start"

const tempDirs: string[] = []

afterEach(() => {
  delete process.env.B12_DATA_DIR
  delete process.env.B12_HOOK_DIR
  for (const dir of tempDirs.splice(0)) {
    rmSync(dir, { recursive: true, force: true })
  }
})

test("sessionStart includes a clipped long latest summary within budget", async () => {
  const base = mkdtempSync(join(tmpdir(), "b12-opencode-"))
  tempDirs.push(base)
  process.env.B12_DATA_DIR = base
  process.env.B12_HOOK_DIR = join(base, "hooks")
  const summaries = join(base, "memory-summaries")
  mkdirSync(summaries, { recursive: true })
  writeFileSync(join(summaries, "demo-latest.md"), "x".repeat(8000))

  const db = {
    path: join(base, "store.db"),
    getContentGuardrails: () => [],
  }

  const context = await sessionStart("demo", "ses_1", db as any)

  expect(context).toContain("## Last Session Summary")
  expect(context.length).toBeLessThanOrEqual(6000)
  expect(context).toContain("x".repeat(1200))
})

function makeStore(): { base: string; db: any } {
  const base = mkdtempSync(join(tmpdir(), "b12-opencode-"))
  tempDirs.push(base)
  process.env.B12_DATA_DIR = base
  process.env.B12_HOOK_DIR = base
  mkdirSync(join(base, "scripts"))   // only this script: with embed_daemon.py beside it the test would start a daemon
  symlinkSync(join(import.meta.dir, "../../../scripts/start_memories.py"), join(base, "scripts", "start_memories.py"))
  const path = join(base, "store.db")
  const store = new Database(path)
  store.exec(`CREATE TABLE memories (content TEXT, tags TEXT, memory_type TEXT, metadata TEXT, created_at REAL, deleted_at REAL, valid_until TEXT);
    INSERT INTO memories VALUES
      ('The backup runs at night.', 'proj:demo', 'decision', '{}', 1000000000, NULL, NULL),
      ('Önbellek artık sunucuda duruyor.', 'proj:demo,user:personal', 'learning', '{}', 1000100000, NULL, NULL),
      ('I am checking the backup now.', 'proj:demo', 'decision', '{"source": "checkpoint"}', 1000200000, NULL, NULL),
      ('The shop has a new logo.', 'proj:shop', 'decision', '{"importance_score": 2.0}', 1000300000, NULL, NULL),
      ('Tabs are fine everywhere.', '', 'preference', '{"importance_score": 2.0}', 1000400000, NULL, NULL)`)
  store.close()
  return { base, db: { path, getContentGuardrails: () => ["Never name customers."] } }
}

test("sessionStart shows the start list the other tools show", async () => {
  const { base, db } = makeStore()

  const context = await sessionStart("demo", "ses_1", db)

  expect(context).toMatch(new RegExp(
    "^## B12 Memory\nSession: ses_1\n\n## Project memories \\(demo\\), the newest first:\n" +
    "- 2001-09-1\\d \\[learning\\] Önbellek artık sunucuda duruyor\\.\n" +
    "- 2001-09-\\d\\d \\[decision\\] The backup runs at night\\.\n\n" +
    "## Content Guardrails\nNever name customers\\.$"))
})

test("sessionStart leaves the list out when there is none, and logs only a failure", async () => {
  const { base, db } = makeStore()
  const without = "## B12 Memory\nSession: ses_1\n\n## Content Guardrails\nNever name customers."

  expect(await sessionStart("empty", "ses_1", db)).toBe(without)
  expect(existsSync(join(base, "memory-logs", "memory-errors.log"))).toBe(false)

  expect(await sessionStart("demo", "ses_1", { ...db, path: join(base, "missing.db") })).toBe(without)
  const lines = readFileSync(join(base, "memory-logs", "memory-errors.log"), "utf-8").split("\n")
  expect(lines).toHaveLength(2)
  expect(lines[0]).toContain("OpenCode start list")
  expect(lines[0]).toContain("no such table")
})

test("sessionStart leaves no piece of a password where a text is cut", async () => {
  const { base, db } = makeStore()
  const secret = "password: ZebraZebra77ZebraZebra88"
  mkdirSync(join(base, "memory-summaries"))
  mkdirSync(join(base, "memory-staging"))
  writeFileSync(join(base, "user-profile.md"), `Mine: ${secret}`)
  writeFileSync(join(base, "memory-summaries", "demo-latest.md"), "x".repeat(1480) + " " + secret)
  writeFileSync(join(base, "memory-staging", "feedback.jsonl"), JSON.stringify({ rating: "-1", query: "y".repeat(60) + " " + secret, feedback: secret }) + "\n")

  const context = await sessionStart("demo", "ses_1", db)

  for (const part of ["Mine: ", "xxx", "yyy"]) expect(context).toContain(part)
  expect(context).not.toContain("Ze")
})

test("sessionStart takes the memories of the project a subfolder belongs to", async () => {
  const { base, db } = makeStore()
  mkdirSync(join(base, "demo", "web", "src"), { recursive: true })
  mkdirSync(join(base, "alone"))
  mkdirSync(join(base, "demo", ".git"))
  const list = async (...folder: string[]) => {
    const text = await sessionStart(folder[folder.length - 1], "ses_1", db, join(base, ...folder))
    return ["The backup runs at night.", "The shop has a new logo."].map((memory) => text.includes(memory))
  }

  expect(await list("demo", "web")).toEqual([true, false])
  expect(await list("demo", "web", "src")).toEqual([true, false])
  expect(await list("demo")).toEqual([true, false])
  expect(await list("alone")).toEqual([false, false])

  writeFileSync(join(base, "demo", "web", "package.json"), "{}")   // a project of its own, as in b12_parent_project
  expect(await list("demo", "web")).toEqual([false, false])
})

test("sessionStart leaves out only the part that fails", async () => {
  const { base, db } = makeStore()
  mkdirSync(join(base, "memory-summaries", "demo-latest.md"), { recursive: true })   // cannot be read as a file
  mkdirSync(join(base, "user-profile.md"))

  const context = await sessionStart("demo", "ses_1", { ...db, getContentGuardrails: () => { throw new Error("no such column: strength") } })

  expect(context).toStartWith("## B12 Memory\nSession: ses_1\n\n## Project memories (demo)")
  const log = readFileSync(join(base, "memory-logs", "memory-errors.log"), "utf-8")
  expect(log.trim().split("\n")).toHaveLength(3)
  expect(log).toContain("OpenCode guardrails: Error: no such column: strength")
})

test("sessionStart cuts the last summary at the end of a line", async () => {
  const { base, db } = makeStore()
  mkdirSync(join(base, "memory-summaries"))
  writeFileSync(join(base, "memory-summaries", "demo-latest.md"), "- We decided to keep the lamp in the hall.\n".repeat(60))

  const summary = (await sessionStart("demo", "ses_1", db)).split("## Last Session Summary\n")[1].split("\n\n")[0].split("\n")

  expect(summary.length).toBeGreaterThan(30)
  expect(new Set(summary)).toEqual(new Set(["- We decided to keep the lamp in the hall."]))
})

test("sessionStart leaves out the summary of a forgotten session", async () => {
  // memory_forget cleans the notes of its own setup only, and another one can share the store
  const { base, db } = makeStore()
  mkdirSync(join(base, "memory-summaries"))
  writeFileSync(join(dirname(db.path), "forgotten-sessions"), "ses_0123456789abcdef\n")
  const shown = []
  for (const line of ["Project: demo | Session: ", "- **Session**: "]) {
    for (const session of ["ses_0123456789abcdef", "ses_0123456789abcdef2"]) {
      writeFileSync(join(base, "memory-summaries", "demo-latest.md"), `# Summary\n${line}${session}\n- The lamp stays.\n`)
      shown.push((await sessionStart("demo", "ses_1", db)).includes("The lamp stays."))
    }
  }

  expect(shown).toEqual([false, true, false, true])
})
