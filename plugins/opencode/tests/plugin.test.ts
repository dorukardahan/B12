import { afterEach, beforeEach, expect, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, utimesSync, writeFileSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"

// The home directory and the B12 folders are read when the module loads, so each case runs in a process of its own.
let home = ""

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), "b12-opencode-plugin-"))
})

afterEach(() => {
  rmSync(home, { recursive: true, force: true })
})

function run(body: string): any {
  const script = `
    import { existsSync, mkdirSync } from "fs"
    import { dirname } from "path"
    import { B12Database, getDbPath } from ${JSON.stringify(join(import.meta.dir, "../src/lib/db"))}
    import plugin from ${JSON.stringify(join(import.meta.dir, "../src/index"))}
    const seed = () => {
      const db = new B12Database(getDbPath())
      db.raw.exec("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT, content_hash TEXT UNIQUE, memory_type TEXT, tags TEXT, metadata TEXT, created_at REAL, updated_at REAL, created_at_iso TEXT, updated_at_iso TEXT, deleted_at REAL, strength REAL, last_accessed_at REAL, valid_until TEXT)")
      db.raw.exec("INSERT INTO memories (content, memory_type, tags, created_at) VALUES ('Never name customers.', 'guardrail', '', 1)")
      db.close()
    }
    let messages = async () => [{ info: { role: "user", id: "m" }, parts: [{ type: "text", text: "please look at the queue" }] }]
    const parents: Record<string, string> = { ses_child: "ses_middle", ses_middle: "ses_1" }, asked: string[] = []
    let get = async ({ path: { id } }: any): Promise<any> => { asked.push(id); return { data: { id, parentID: parents[id] } } }
    const load = () => plugin({ client: { session: { messages: () => messages(), get: (options: any) => get(options) } }, directory: "/work/demo" } as any) as any
    const system = async (hooks: any, sessionID?: string, prompt = "You are a coding agent.") => {
      const output = { system: [prompt] }
      await hooks["experimental.chat.system.transform"]({ sessionID }, output)
      if (output.system.length !== 1 || !output.system[0].startsWith(prompt)) throw new Error("not one message")
      return output.system[0].slice(prompt.length)
    }
    const idle = (hooks: any, sessionID = "ses_1") => hooks.event({ event: { type: "session.idle", properties: { sessionID } } })
    ${body}
  `
  const file = join(home, "case.ts")
  writeFileSync(file, script)
  const result = Bun.spawnSync([process.execPath, file], {
    env: { PATH: process.env.PATH, HOME: home, B12_DATA_DIR: join(home, ".B12"), B12_HOOK_DIR: join(home, "none"), B12_DISABLE_DAEMON: "1" },
  })
  if (result.exitCode !== 0) throw new Error(result.stderr.toString())
  return JSON.parse(result.stdout.toString())
}

const errors = () => {
  const file = join(home, ".B12", "memory-logs", "memory-errors.log")
  return existsSync(file) ? readFileSync(file, "utf-8").trim().split("\n") : []
}

const TITLE = "You are a title generator. You output ONLY a thread title."

test("every request of a session gets the same start text with its id, and the one for the title gets none", () => {
  const [title, first, between, later, other, none] = run(`
    seed()
    const hooks = await load(), texts = [await system(hooks, "ses_1", ${JSON.stringify(TITLE)}), await system(hooks, "ses_1")]
    const db = new B12Database(getDbPath())
    db.raw.exec("UPDATE memories SET content = 'Something else now.'")   // what changes in the store changes no prompt
    db.close()
    texts.push(await system(hooks, "ses_1", ${JSON.stringify(TITLE)}), await system(hooks, "ses_1"), await system(hooks, "ses_2"), await system(hooks))
    console.log(JSON.stringify(texts))`)

  expect([title, between, none]).toEqual(["", "", ""])
  expect(first).toContain("\nSession: ses_1\n")
  expect(first).toContain("Never name customers.")
  expect(later).toBe(first)
  expect(other).toContain("\nSession: ses_2\n")
  expect(other).toContain("Something else now.")
})

test("the start text is a message of its own only when there is no other", () => {
  const system = run(`
    const hooks = await load(), output = { system: [] as string[] }
    await hooks["experimental.chat.system.transform"]({ sessionID: "ses_1" }, output)
    console.log(JSON.stringify(output.system))`)

  expect(system).toEqual(["## B12 Memory\nSession: ses_1"])
})

test("the first request of a session deletes the folders of sessions that ended a month ago, and nothing else", () => {
  const project = join(home, ".B12", "memory-staging", "demo")
  const files = {
    "ses_old/working-memory.json": 31, "ses_old/feedback.jsonl": 40, "ses_used/working-memory.json": 40, "ses_used/feedback.jsonl": 29,
    "ses_1/working-memory.json": 40, "ses_nested/deep/x.json": 40, "sessions/x.json": 40, "ses_.json": 40, "checkpoint/x.jsonl": 40, "../other/ses_old/x.json": 40,
  }
  for (const [name, days] of Object.entries(files)) {
    const file = join(project, name), then = Date.now() / 1000 - days * 86400
    mkdirSync(join(file, ".."), { recursive: true })
    writeFileSync(file, "{}")
    utimesSync(file, then, then)
  }
  mkdirSync(join(project, "ses_empty"))

  run(`await system(await load(), "ses_1"); console.log("true")`)

  expect(readdirSync(project).sort()).toEqual(["checkpoint", "ses_.json", "ses_1", "ses_empty", "ses_nested", "ses_used", "sessions"])
  expect(existsSync(join(project, "ses_nested/deep/x.json"))).toBe(true)
  expect(existsSync(join(project, "../other/ses_old/x.json"))).toBe(true)
})

test("the start text stays the same when the store appears after the first request", () => {
  const [first, later] = run(`
    const hooks = await load(), first = await system(hooks, "ses_1")
    seed()
    console.log(JSON.stringify([first, await system(hooks, "ses_1")]))`)

  expect(first).toContain("\nSession: ses_1")
  expect(later).toBe(first)
})

test("a subagent belongs to the session at the top, and writes no summary of its own", () => {
  const staging = join(home, ".B12", "memory-staging")
  const [text, asked] = run(`
    seed()
    const hooks = await load(), text = await system(hooks, "ses_child")
    await Promise.all([1, 2].map(() => hooks["tool.execute.after"]({ tool: "edit", sessionID: "ses_child", args: { filePath: "/work/demo/a.ts" } }, { output: "x" })))
    await idle(hooks, "ses_child")
    console.log(JSON.stringify([text, asked]))`)

  expect(text).toContain("\nSession: ses_1\n")
  expect(asked).toEqual(["ses_child", "ses_middle", "ses_1"])   // once
  expect(existsSync(join(home, ".B12", "memory-summaries", "demo-latest.md"))).toBe(false)
  expect(readFileSync(join(staging, "demo", "ses_child", "working-memory.json"), "utf-8")).toContain('"session_id": "ses_1"')
  expect(readFileSync(join(staging, "demo", "ses_child", "feedback.jsonl"), "utf-8").match(/"session_id":"ses_1"/g)).toHaveLength(2)
  expect(errors().filter((line) => !line.includes("start list"))).toEqual([])   // there are no scripts here
})

test("nothing is written about a new subagent of a forgotten session", () => {
  run(`
    seed()
    await Bun.write(dirname(getDbPath()) + "/forgotten-sessions", "ses_1\\n")
    const hooks = await load()
    await hooks["tool.execute.after"]({ tool: "edit", sessionID: "ses_child", args: { filePath: "/work/demo/a.ts" } }, { output: "x" })
    await idle(hooks, "ses_child")
    await hooks["experimental.session.compacting"]({ sessionID: "ses_child" }, { context: [] })
    console.log("true")`)

  expect(existsSync(join(home, ".B12"))).toBe(false)
})

test("a session whose parent cannot be looked up counts as one of its own, and the log says so once", () => {
  const texts = run(`
    seed()
    get = async () => { throw new Error("no connection") }
    const hooks = await load(), texts = [await system(hooks, "ses_child")]
    get = async () => ({ error: { name: "NotFoundError" } })
    texts.push(await system(hooks, "ses_middle"))
    console.log(JSON.stringify(texts))`)

  expect(texts[0]).toContain("\nSession: ses_child\n")
  expect(texts[1]).toContain("\nSession: ses_middle\n")
  expect(errors().filter((line) => line.includes("OpenCode parent session"))).toHaveLength(1)
})

test("a store that cannot be opened costs one line in the log and no turn", () => {
  const hooks = `
    for (let i = 0; i < 3; i++) {
      const hooks = await load()
      await system(hooks, "ses_1")
      await hooks["chat.message"]({ sessionID: "ses_1" }, { message: {}, parts: [{ id: "prt_1", type: "text", text: "where is the queue" }] })
      await hooks["tool.execute.after"]({ tool: "read", sessionID: "ses_1", args: {} }, { output: "x" })
      await idle(hooks)
      await hooks.dispose()
    }
    console.log("true")`

  expect(run(hooks)).toBe(true)
  expect(errors()).toHaveLength(1)
  expect(errors()[0]).toContain("OpenCode store: Error:")
  expect(errors()[0]).toContain("does not exist")

  run(`mkdirSync(dirname(getDbPath()), { recursive: true }); await Bun.write(getDbPath(), "no database, only a text that is long enough"); ${hooks}`)
  expect(errors()).toHaveLength(2)
  expect(errors()[1]).toContain("file is not a database")
})

test("no hook throws into OpenCode, whatever it is given", () => {
  const thrown = run(`
    seed()
    const hooks = await load(), thrown = []
    messages = async () => { throw new Error("no connection") }
    for (const [name, hook] of Object.entries(hooks) as any) {
      for (const args of [[], [{}, {}], [{ sessionID: "ses_1", tool: "B12_memory_store", event: { type: "session.idle", properties: { sessionID: "ses_1" } } }, {}]]) {
        if (name === "event" && !args[0]?.event) continue   // OpenCode always sends one
        try { await hook(...args) } catch (err) { thrown.push(name + ": " + err) }
      }
    }
    console.log(JSON.stringify(thrown))`)

  expect(thrown).toEqual([])
  expect(errors().some((line) => line.includes("no connection"))).toBe(true)
})

test("the end of OpenCode waits for the work after the last turn, but not longer than a second", () => {
  const summary = join(home, ".B12", "memory-summaries", "demo-latest.md")
  const end = (delay: number) => run(`
    if (!existsSync(getDbPath())) seed()
    const hooks = await load(), all = messages
    messages = async () => { await Bun.sleep(${delay}); return all() }
    void idle(hooks)   // as OpenCode does
    const start = Date.now()
    await hooks.dispose()
    console.log(Date.now() - start)
    process.exit()`)

  expect(end(3000)).toBeLessThan(1500)
  expect(existsSync(summary)).toBe(false)
  expect(errors()).toHaveLength(1)
  expect(errors()[0]).toContain("ended before the last turn was stored")

  expect(end(200)).toBeLessThan(1000)
  expect(readFileSync(summary, "utf-8")).toContain("please look at the queue")
  expect(errors()).toHaveLength(1)
})
