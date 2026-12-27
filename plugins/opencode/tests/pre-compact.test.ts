import { afterEach, expect, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "fs"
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

/** Hooks whose extraction finds one decision, and during which memory_forget lists the session. */
function forgottenMeanwhile(base: string): void {
  mkdirSync(join(base, "scripts"))
  writeFileSync(join(base, "scripts", "opencode_extract.py"), `import json, os, sys
texts = json.load(sys.stdin)["texts"]
with open(os.path.join(os.path.dirname(__file__), "..", "forgotten-sessions"), "w") as f:
    f.write("ses_0123456789abcdef\\n")
print(json.dumps([[{"content": t, "category": "decision", "score": 8}] for t in texts]))`)
  process.env.B12_HOOK_DIR = base
}

test("preCompact writes nothing when the session is forgotten during the extraction", async () => {
  const base = makeBase(), scripts = process.env.B12_HOOK_DIR
  let stores = 0, summary = "?"
  forgottenMeanwhile(base)
  try {
    summary = await preCompact([{ role: "assistant", content: "We decided to forget this session while its sentences are read, and that takes longer than the user needs to say so." }],
      "ses_0123456789abcdef", "demo", base, { path: join(base, "store.db"), store: () => ({ id: ++stores }) } as any)
  } finally {
    process.env.B12_HOOK_DIR = scripts
  }

  expect(existsSync(join(base, "forgotten-sessions"))).toBe(true)
  expect([summary, stores]).toEqual(["", 0])
  expect(readdirSync(join(base, "memory-staging"))).toEqual([])
})

test("preCompact stops without an error in the log when the store refuses a forgotten session", async () => {
  const base = makeBase()
  let calls = 0
  const db = { path: join(base, "store.db"), store: () => { calls++; throw new Error("B12: memory_forget was told to forget this session") } }

  await preCompact([{ role: "assistant", content: "We decided to paint the third door green, because the old colour was hard to see. We decided to paint the fourth door blue on the same day." }],
    "ses_0123456789abcdef", "demo", base, db as any)

  expect(calls).toBe(1)
  expect(existsSync(join(base, "memory-logs", "memory-errors.log"))).toBe(false)
})
