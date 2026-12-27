import { afterEach, beforeEach, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "fs"
import { join } from "path"
import { tmpdir } from "os"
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
])("extractStatements returns empty lists after %s and logs one line", async (_, script, timeout, reason) => {
  process.env.B12_HOOK_DIR = base
  if (script) {
    mkdirSync(join(base, "scripts"))
    writeFileSync(join(base, "scripts", "opencode_extract.py"), script)
  }

  // More text than a pipe holds, so that a script which reads nothing breaks it.
  expect(await extractStatements(["We decided to keep it.", "x".repeat(300_000)], timeout)).toEqual([[], []])

  const lines = readFileSync(join(base, "memory-logs", "memory-errors.log"), "utf-8").split("\n")
  expect(lines).toHaveLength(2)
  expect(lines[0]).toContain(reason)
})

test("extractStatements does not throw when the log cannot be written either", async () => {
  process.env.B12_HOOK_DIR = base
  process.env.B12_DATA_DIR = "/dev/null"

  expect(await extractStatements(["We decided to keep it."])).toEqual([[]])
})
