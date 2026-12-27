import { afterEach, expect, test } from "bun:test"
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"
import { preCompact } from "../src/hooks/pre-compact"

const tempDirs: string[] = []
process.env.B12_HOOK_DIR = join(import.meta.dir, "../../..")   // the scripts of this checkout

afterEach(() => {
  delete process.env.B12_DATA_DIR
  for (const dir of tempDirs.splice(0)) {
    rmSync(dir, { recursive: true, force: true })
  }
})

function makeBase(): string {
  const base = mkdtempSync(join(tmpdir(), "b12-opencode-precompact-"))
  tempDirs.push(base)
  process.env.B12_DATA_DIR = base
  return base
}

test("preCompact includes modified files from working memory", async () => {
  const base = makeBase()
  const summary = await preCompact(
    [{ role: "user", content: "please compact this session" }],
    "session-123456",
    "demo",
    base,
    { store: () => ({ id: 1 }) } as any,
    ["src/router.ts"],
  )

  expect(summary).toContain("FILES MODIFIED:")
  expect(summary).toContain("src/router.ts")
})

test("preCompact stores high-value assistant decisions and ignores short noise", async () => {
  const base = makeBase()
  const stored: Array<{ memory_type?: string; content: string }> = []
  const db = {
    store: (entry: { memory_type?: string; content: string }) => {
      stored.push(entry)
      return { id: stored.length }
    },
    storeEmbedding: () => {},
  }

  const summary = await preCompact(
    [
      { role: "assistant", content: "too short" },
      {
        role: "assistant",
        content:
          "We decided to preserve project-scoped modified files before OpenCode hook compaction because next-session recall depends on file context. " +
          "This decision keeps compact-time memory grounded in the actual worktree surface.",
      },
    ],
    "session-learning",
    "demo",
    base,
    db as any,
  )

  expect(summary).toContain("RECENT WORK:")
  expect(stored.some((entry) => entry.memory_type === "decision")).toBe(true)
})

test("preCompact keeps a long statement whole, also when it stands late in the reply", async () => {
  const base = makeBase()
  const stored: string[] = []
  const db = { store: (entry: { content: string }) => ({ id: stored.push(entry.content) }), storeEmbedding: () => {} }
  const sentence = "For the nightly export we decided to write one file per customer instead of a single archive, because a " +
    "broken download then costs one customer a retry and not all of them, and because the support team can send a " +
    "missing file again without starting the export from the beginning."
  expect(sentence.length).toBeGreaterThan(200)

  const summary = await preCompact(
    [{ role: "assistant", content: `${"The export page shows the new columns. ".repeat(12)}${sentence} The page is live.` }],
    "session-whole",
    "demo",
    base,
    db as any,
  )

  expect(summary).toContain(`  [decision] ${sentence}\n`)
  expect(stored).toEqual([`[decision] ${sentence}`])
})

test("preCompact prefers the latest statements when not all of them fit", async () => {
  const base = makeBase()
  const stored: string[] = []
  const db = { store: (entry: { content: string }) => ({ id: stored.push(entry.content) }), storeEmbedding: () => {} }
  const decision = (n: number) => `For gate ${n} of the station we decided to print the departure times in two columns, because the ` +
    "travellers read them from the stairs, and one long column does not leave enough room for the names of the stops in between."

  const summary = await preCompact(
    Array.from({ length: 50 }, (_, n) => ({ role: "assistant", content: decision(n + 1) })),
    "session-latest", "demo", base, db as any,
  )

  expect(stored).toEqual([50, 49, 48, 47, 46].map((n) => `[decision] ${decision(n)}`))
  expect(summary).toContain(`RECENT WORK:\n  [decision] ${decision(50)}\n  [decision] ${decision(49)}\n`)
  expect(summary).not.toContain(decision(1))
})

test("preCompact writes nothing about a forgotten session, and its rows name the session", async () => {
  const base = makeBase()
  const sessions: unknown[] = []
  const db = { path: join(base, "store.db"), store: (entry: any) => ({ id: sessions.push(entry.metadata.session_id) }) }
  const compact = () => preCompact(
    [{ role: "assistant", content: "We decided to keep the parser in a worker thread because the main loop was blocked by the uploads every morning." }],
    "ses_0123456789abcdef", "demo", base, db as any,
  )

  writeFileSync(join(base, "forgotten-sessions"), "ses_01234567\r\n")
  expect(await compact()).toBe("")
  expect(sessions).toEqual([])
  expect(existsSync(join(base, "memory-staging"))).toBe(false)

  rmSync(join(base, "forgotten-sessions"))
  expect(await compact()).toContain("Session: ses_0123456789abcdef\n")
  expect(sessions).toEqual(["ses_0123456789abcdef"])
})

test("preCompact leaves no piece of a pasted password where a request is cut", async () => {
  const base = makeBase()
  const db = { path: join(base, "store.db"), store: () => ({ id: 1 }) }
  const user = (before: number) => ({ role: "user", content: "x".repeat(before) + " password: ZebraZebra77ZebraZebra88" })

  const summary = await preCompact([user(170), user(180), user(270), user(280)], "ses_0123456789abcdef", "demo", base, db as any)

  expect(summary).toContain("USER REQUESTS:\n  - xxx")
  expect(summary).not.toContain("Ze")
})
