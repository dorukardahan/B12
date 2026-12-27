import { afterEach, beforeEach, expect, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"
import { logError } from "../src/lib/python"
import { extractStatements } from "../src/lib/statements"

const CHECKOUT = join(import.meta.dir, "../../..")
let base = ""

beforeEach(() => {
  base = mkdtempSync(join(tmpdir(), "b12-opencode-statements-"))
  process.env.B12_DATA_DIR = base
  process.env.B12_HOOK_DIR = CHECKOUT
})

afterEach(() => {
  delete process.env.B12_DATA_DIR
  process.env.B12_HOOK_DIR = CHECKOUT
  rmSync(base, { recursive: true, force: true })
})

test("extractStatements returns one list per text, in whole sentences", async () => {
  const decision = "After the second test run we decided to keep the parser in a worker, because it blocked the page."
  const learning = "Meğer tarayıcı önbelleği her açılışta siliyormuş."

  expect(await extractStatements([`All tests pass. ${decision}`, "Nothing to report.", `Testler geçti. ${learning}`])).toEqual([
    [{ content: decision, category: "decision", score: 8 }],
    [],
    [{ content: learning, category: "learning", score: 7 }],
  ])
})

test.each([
  ["a missing script", null, 10_000, "No such file"],
  ["a crash", "raise RuntimeError('no\\npatterns')", 10_000, "patterns"],
  ["output that is no JSON", "print('hello')", 10_000, "JSON"],
  ["too few lists", "print('[[]]')", 10_000, "unexpected output"],
  ["a script that hangs", "import time; time.sleep(30)", 500, "stopped after 500 ms"],
])("extractStatements returns empty lists after %s and logs one line", async (name, script, timeout, reason) => {
  process.env.B12_HOOK_DIR = base
  if (script) {
    mkdirSync(join(base, "scripts"))
    writeFileSync(join(base, "scripts", "opencode_extract.py"), script)
  }

  // More text than a pipe holds, so that a script which reads nothing breaks it.
  expect(await extractStatements([`We decided to keep ${name}.`, name + "x".repeat(300_000)], timeout)).toEqual([[], []])

  const lines = readFileSync(join(base, "memory-logs", "memory-errors.log"), "utf-8").split("\n")
  expect(lines).toHaveLength(2)
  expect(lines[0]).toContain(reason)
})

test("extractStatements does not throw when the log cannot be written either", async () => {
  process.env.B12_HOOK_DIR = base
  process.env.B12_DATA_DIR = "/dev/null"

  expect(await extractStatements(["We decided to keep it."])).toEqual([[]])
})

test("extractStatements sends only texts it has not read yet, and starts nothing without one", async () => {
  // Answers each text with itself, and notes what each run was sent.
  const script = `import json, os, sys
texts = json.load(sys.stdin)["texts"]
with open(os.path.join(os.path.dirname(__file__), "runs"), "a") as f:
    f.write(json.dumps(texts) + "\\n")
if "broken" in texts:
    sys.exit("broken")
print(json.dumps([[{"content": t, "category": "decision", "score": 8}] for t in texts]))`
  const runs = () => readFileSync(join(base, "scripts", "runs"), "utf-8").trim().split("\n").map((line) => JSON.parse(line))
  const contents = async (...texts: string[]) => (await extractStatements(texts)).map((list) => list.map((s) => s.content))
  process.env.B12_HOOK_DIR = base
  mkdirSync(join(base, "scripts"))
  writeFileSync(join(base, "scripts", "opencode_extract.py"), script)

  expect(await contents("first", "second", "first")).toEqual([["first"], ["second"], ["first"]])
  expect(await contents("first", "second", "third")).toEqual([["first"], ["second"], ["third"]])
  expect(await contents("third", "first")).toEqual([["third"], ["first"]])
  expect(runs()).toEqual([["first", "second"], ["third"]])

  expect(await contents("first", "broken", "fourth")).toEqual([["first"], [], []])
  expect(await contents("first", "fourth")).toEqual([["first"], ["fourth"]])
  expect(runs().slice(2)).toEqual([["broken", "fourth"], ["fourth"]])
  expect(existsSync(join(base, "memory-logs", "memory-errors.log"))).toBe(true)

  const many = Array.from({ length: 1200 }, (_, i) => `reply ${i}`)   // a long session that is opened again
  expect((await contents(...many)).filter((list) => list.length === 0)).toHaveLength(200)
  expect(await contents(...many)).toEqual(many.map((text) => [text]))
  expect(runs().slice(4).map((texts) => texts.length)).toEqual([1000, 200])
})

test("logError keeps a password out of the log", () => {
  logError("test", new Error("Unexpected text: password=ZebraZebra77ZebraZebra88"))

  expect(readFileSync(join(base, "memory-logs", "memory-errors.log"), "utf-8")).toContain("Unexpected text: password=[REDACTED:generic]")
})

test("a session that is opened again gives its latest replies first, as many as are read before OpenCode ends", async () => {
  const reply = (n: number) => `${"The page shows the list of the week. ".repeat(260)}We decided to give shelf ${n} of the store its own colour.`
  const texts = Array.from({ length: 40 }, (_, n) => reply(n))

  const first = await extractStatements(texts)
  expect(first.map((found) => found.length)).toEqual([...Array(25).fill(0), ...Array(15).fill(1)])
  const second = await extractStatements(texts)
  expect(second.filter((found) => found.length === 1)).toHaveLength(30)
})

test("extractStatements sends no text a third time that was in two failed batches", async () => {
  process.env.B12_HOOK_DIR = base
  mkdirSync(join(base, "scripts"))
  writeFileSync(join(base, "scripts", "opencode_extract.py"), `import json, os, sys
texts = json.load(sys.stdin)["texts"]
if "too hard" in texts:
    sys.exit("too hard")
print(json.dumps([[{"content": t, "category": "decision", "score": 8}] for t in texts]))`)
  const found = async (...texts: string[]) => (await extractStatements(texts)).map((list) => list.length)

  expect(await found("too hard")).toEqual([0])
  expect(await found("too hard", "after it 1")).toEqual([0, 0])
  expect(await found("too hard", "after it 1", "after it 2")).toEqual([0, 1, 1])
  expect(readFileSync(join(base, "memory-logs", "memory-errors.log"), "utf-8").trim().split("\n")).toHaveLength(2)
})
