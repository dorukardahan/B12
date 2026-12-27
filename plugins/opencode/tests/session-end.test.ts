import { afterEach, expect, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"
import { B12Database } from "../src/lib/db"
import { preCompact } from "../src/hooks/pre-compact"
import { sessionEnd } from "../src/hooks/session-end"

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

let sessions = 0   // each its own: a session offers nothing twice
async function storedAfter(reply: string): Promise<string[]> {
  const base = makeBase()
  const stored: string[] = []
  const db = { store: (entry: { content: string }) => ({ id: stored.push(entry.content) }), storeEmbedding: () => {} }
  await sessionEnd([{ role: "assistant", content: reply }], `sess-whole-${++sessions}`, "demo", base, db as any)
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

test("sessionEnd stores the latest of more statements than it takes, and keeps the order of the summary", async () => {
  const base = makeBase()
  const stored: string[] = []
  const db = { store: (entry: { content: string }) => ({ id: stored.push(entry.content) }), storeEmbedding: () => {} }
  const decision = (n: number) => `We decided to give shelf ${n} of the store its own colour on the map.`

  await sessionEnd(
    [
      { role: "assistant", content: "Always use the metric system for the sizes of the shelves." },
      ...Array.from({ length: 23 }, (_, n) => ({ role: "assistant" as const, content: decision(n + 1) })),
      { role: "assistant", content: "The map was empty because the error was caused by a missing index on the shelves table." },
    ],
    "sess-latest", "demo", base, db as any,
  )

  expect(stored).toHaveLength(20)
  expect(stored[0]).toStartWith("[preference]")   // weighs more, although it is the oldest
  expect(stored[1]).toStartWith("[error]")
  expect(stored.slice(2)).toEqual(Array.from({ length: 18 }, (_, n) => `[decision] ${decision(23 - n)}`))
  const summary = readFileSync(join(base, "memory-summaries", "demo-latest.md"), "utf-8")
  expect(summary).toContain(`## Decisions Made\n${[19, 20, 21, 22, 23].map((n) => `- ${decision(n)}\n`).join("")}\n`)
})

test("sessionEnd stores the latest statement of one reply that holds more than it takes", async () => {
  const decisions = Array.from({ length: 24 }, (_, n) => `We decided to give room ${n + 1} of the museum its own colour on the plan.`)

  const stored = await storedAfter(decisions.join("\n\n"))

  expect(stored).toEqual(decisions.slice(4).reverse().map((d) => `[decision] ${d}`))
})

test("sessionEnd stores the last statements of a reply, whatever pattern found them", async () => {
  const sentence = [
    (n: number) => `We decided to give room ${n} of the museum its own colour on the plan.`,
    (n: number) => `The error of room ${n} was caused by a missing index on the table.`,
    (n: number) => `We are blocked by the missing plan of room ${n} on the first floor.`,
  ]
  const texts = Array.from({ length: 25 }, (_, n) => sentence[n % 3](n))
  const errors = Array.from({ length: 21 }, (_, n) => sentence[1](n))

  expect((await storedAfter(texts.join(" "))).map((row) => row.replace(/^\[\w+\] /, ""))).toEqual(texts.slice(5).reverse())
  expect((await storedAfter([...errors, sentence[0](99)].join("\n\n")))[0]).toBe(`[decision] ${sentence[0](99)}`)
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

test("sessionEnd writes nothing about a forgotten session, and its rows name the session", async () => {
  const base = makeBase()
  const sessions: unknown[] = []
  const db = { path: join(base, "store.db"), store: (entry: any) => ({ id: sessions.push(entry.metadata.session_id) }) }
  const end = () => sessionEnd(
    [{ role: "assistant", content: "We decided to keep the parser in a worker thread because the main loop was blocked." }],
    "ses_0123456789abcdef", "demo", base, db as any,
  )

  for (const known of ["ses_0123456789abcdef", "ses_01234567"]) {   // the whole id, or its first twelve characters
    writeFileSync(join(base, "forgotten-sessions"), `ses_another_one\n${known}\n`)
    await end()
  }
  expect(sessions).toEqual([])
  expect(existsSync(join(base, "memory-summaries"))).toBe(false)

  writeFileSync(join(base, "forgotten-sessions"), "ses_another_one\n\nses_\nses_0123456\nses_012345678\nses_0123456789abcdef-2\n")   // no other beginning
  await end()
  expect(sessions).toEqual(["ses_0123456789abcdef"])
  for (const name of ["demo-latest.md", "demo-handoff.md", "global-latest.md"]) {
    expect(readFileSync(join(base, "memory-summaries", name), "utf-8")).toContain("| Session: ses_0123456789abcdef\n")
  }
})

test("sessionEnd does not take a session for another one whose whole id is its beginning", async () => {
  const base = makeBase()
  let stores = 0
  const db = { path: join(base, "store.db"), store: () => ({ id: ++stores }) }
  writeFileSync(join(base, "forgotten-sessions"), "release-notes\n")

  for (const id of ["release-notes", "release-notes-2"]) {
    await sessionEnd([{ role: "assistant", content: "We decided to keep the parser in a worker thread because the main loop was blocked." }], id, "demo", base, db as any)
    expect(stores).toBe(id === "release-notes" ? 0 : 1)
  }
})

test("sessionEnd leaves no piece of a pasted password where a request is cut", async () => {
  const base = makeBase()
  const db = { path: join(base, "store.db"), store: () => ({ id: 1 }) }

  await sessionEnd(
    Array.from({ length: 8 }, (_, n) => ({ role: "user" as const, content: "x".repeat(300 - 16 - n * 3) + " password: ZebraZebra77ZebraZebra88" })),
    "ses_0123456789abcdef", "demo", base, db as any,
  )

  for (const name of ["demo-latest.md", "demo-handoff.md", "global-latest.md"]) {
    expect(readFileSync(join(base, "memory-summaries", name), "utf-8")).not.toContain("Ze")
  }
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

test("sessionEnd writes nothing when the session is forgotten during the extraction", async () => {
  const base = makeBase(), scripts = process.env.B12_HOOK_DIR
  let stores = 0
  forgottenMeanwhile(base)
  try {
    await sessionEnd([{ role: "assistant", content: "We decided to forget this session while its sentences are read." }],
      "ses_0123456789abcdef", "demo", base, { path: join(base, "store.db"), store: () => ({ id: ++stores }) } as any)
  } finally {
    process.env.B12_HOOK_DIR = scripts
  }

  expect(existsSync(join(base, "forgotten-sessions"))).toBe(true)
  expect(stores).toBe(0)
  expect(existsSync(join(base, "memory-summaries", "demo-latest.md"))).toBe(false)
})

test("sessionEnd stops without an error in the log when the store refuses a forgotten session", async () => {
  const base = makeBase(), db = new B12Database(join(base, "store.db"))
  db.raw.exec(`CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, content_hash TEXT UNIQUE, memory_type TEXT, tags TEXT, metadata TEXT, created_at REAL, updated_at REAL, created_at_iso TEXT, updated_at_iso TEXT, deleted_at REAL, strength REAL, valid_until TEXT);
    CREATE TRIGGER b12_forgotten_sessions_stay_out BEFORE INSERT ON memories WHEN json_extract(NEW.metadata, '$.session_id') = 'ses_0123456789abcdef'
    BEGIN SELECT RAISE(ABORT, 'B12: memory_forget was told to forget this session'); END`)
  let calls = 0
  const store = db.store.bind(db)
  db.store = (options) => { calls++; return store(options) }
  const end = (id: string) => sessionEnd(
    [{ role: "assistant", content: "We decided to paint the first door green. We decided to paint the second door blue." }], id, "demo", base, db)

  await end("ses_0123456789abcdef")
  expect(calls).toBe(1)
  expect(existsSync(join(base, "memory-logs", "memory-errors.log"))).toBe(false)

  await end("ses_9876543210abcdef")   // the store takes rows of other sessions
  expect(db.raw.prepare("SELECT count(*) AS n FROM memories").get().n).toBe(2)
  db.close()
})

function realStore(base: string): B12Database {
  const db = new B12Database(join(base, "store.db"))
  db.raw.exec("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, content_hash TEXT UNIQUE, memory_type TEXT, tags TEXT, metadata TEXT, created_at REAL, updated_at REAL, created_at_iso TEXT, updated_at_iso TEXT, deleted_at REAL, strength REAL, valid_until TEXT)")
  return db
}
const contents = (db: B12Database) => db.raw.prepare("SELECT content FROM memories ORDER BY id").all().map((row) => row.content)
const reply = (content: string) => ({ role: "assistant" as const, content })

test("sessionEnd and preCompact do not bring back a memory that was erased, and store what is new", async () => {
  const base = makeBase(), db = realStore(base)
  const erased = "Let's use the red door for the parcels, because the green one sticks in the winter and nobody hears the bell."
  const messages = [reply(erased)]
  await sessionEnd(messages, "ses_erased", "demo", base, db)
  expect(contents(db)).toEqual([`[decision] ${erased}`])
  db.raw.exec("DELETE FROM memories")

  await sessionEnd(messages, "ses_erased", "demo", base, db)
  await preCompact(messages, "ses_erased", "demo", base, db)
  messages.push(reply("We decided to paint the letter box yellow, because the old colour was hard to see."))
  await sessionEnd(messages, "ses_erased", "demo", base, db)

  expect(contents(db)).toEqual(["[decision] We decided to paint the letter box yellow, because the old colour was hard to see."])
  db.close()
})

test("sessionEnd offers a statement again when the store was busy", async () => {
  const base = makeBase(), db = realStore(base), store = db.store.bind(db)
  const messages = [reply("We decided to put the bench beside the pond, because the shade is there in the afternoon.")]
  db.store = () => { throw new Error("database is locked") }
  await sessionEnd(messages, "ses_busy", "demo", base, db)
  db.store = store

  await sessionEnd(messages, "ses_busy", "demo", base, db)

  expect(contents(db)).toHaveLength(1)
  db.close()
})

test("sessionEnd gives no place to what is in the store already or said twice", async () => {
  const base = makeBase(), db = realStore(base)
  const decision = (n: number) => `We decided to give tower ${n} of the castle its own flag on the wall.`
  const learning = "I learned that the bridge of the castle opens only when the wind is weak."
  const old = Array.from({ length: 20 }, (_, n) => reply(decision(n)))
  await sessionEnd(old, "ses_places", "demo", base, db)
  expect(contents(db)).toHaveLength(20)

  await sessionEnd([...old, ...old, reply(learning)], "ses_places", "demo", base, db)
  expect(contents(db).slice(20)).toEqual([`[learning] ${learning}`])

  db.raw.exec("DELETE FROM memories WHERE memory_type = 'learning'")
  await sessionEnd([...old, reply(learning)], "ses_places_2", "demo", base, db)   // as another process: "run --continue"
  expect(contents(db).slice(20)).toEqual([`[learning] ${learning}`])
  db.close()
})

test("sessionEnd shows the latest requests of the user, in their order", async () => {
  const base = makeBase()

  await sessionEnd(Array.from({ length: 14 }, (_, n) => ({ role: "user" as const, content: `Please look at window ${n === 13 ? 6 : n}` })),
    "ses_requests", "demo", base, { path: join(base, "store.db"), store: () => ({ id: 1 }) } as any)

  const requests = readFileSync(join(base, "memory-summaries", "demo-latest.md"), "utf-8").match(/window \d+/g)
  expect(requests).toEqual([3, 4, 5, 7, 8, 9, 10, 11, 12, 6].map((n) => `window ${n}`))
})

test("sessionEnd lists the files that were changed, not those a reply names", async () => {
  const base = makeBase()
  const db = { path: join(base, "store.db"), store: () => ({ id: 1 }) } as any
  const end = async (...files: string[]) => {
    await sessionEnd([reply("I looked at config.json and src/a.ts and left both as they are, because the values are right.")], "ses_changed", "demo", base, db, files)
    return readFileSync(join(base, "memory-summaries", "demo-latest.md"), "utf-8")
  }

  expect(await end("src/b.ts", "README.md")).toEndWith("## Files Modified\n- README.md\n- src/b.ts\n")
  expect(await end()).not.toContain("Files Modified")
})

test("sessionEnd and preCompact store a kind of statement under one name", async () => {
  const base = makeBase(), rows: string[] = []
  const db = { path: join(base, "store.db"), store: (row: any) => ({ id: rows.push(`${row.memory_type} ${row.metadata.type} ${row.content.slice(0, 14)}`) }) } as any
  const messages = [reply("The new parser works better than the old one on long lines of the log. Let's use the second shelf for the boxes of the archive instead of the first.")]

  await preCompact(messages, "ses_kinds_1", "demo", base, db)
  const compaction = rows.splice(0).sort()
  await sessionEnd(messages, "ses_kinds_2", "demo", base, db)

  expect(compaction).toEqual(["decision decision [decision] Let", "preference preference [preference] T"])
  expect(rows.sort()).toEqual(compaction)
})

test("sessionEnd and preCompact store the statements of a subagent and write no file about it", async () => {
  const base = makeBase()
  let stores = 0
  const db = { path: join(base, "store.db"), store: () => ({ id: ++stores }) } as any
  const say = (n: number) => [reply(`We decided to paint gate ${n} of the garden green, because the old colour was hard to see in the evening light.`)]

  await sessionEnd(say(1), "ses_top", "demo", base, db, [], true)
  expect(await preCompact(say(2), "ses_top", "demo", base, db, [], true)).toContain("gate 2")

  expect(stores).toBe(2)
  for (const folder of ["memory-summaries", "memory-staging"]) expect(existsSync(join(base, folder)) ? readdirSync(join(base, folder)) : []).toEqual([])
})
