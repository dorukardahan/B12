import { execFile } from "node:child_process"
import { appendFileSync, existsSync, mkdirSync } from "node:fs"
import { join } from "node:path"
import { homedir } from "os"

export interface Statement {
  content: string
  category: string
  score: number
}

function runPython(input: string, timeout: number): Promise<string> {
  const hookDir = process.env.B12_HOOK_DIR || join(homedir(), ".B12", "hooks")
  const venvPython = join(homedir(), ".local", "b12-venv", "bin", "python3")
  const { PATH, HOME, B12_DISABLE_PII_SCRUB } = process.env
  return new Promise((resolve, reject) => {
    const child = execFile(
      existsSync(venvPython) ? venvPython : "python3",
      [join(hookDir, "scripts", "opencode_extract.py")],
      { timeout, maxBuffer: Infinity, env: { PATH, HOME, B12_DISABLE_PII_SCRUB } },
      (err, stdout, stderr) => {
        if (!err) resolve(stdout)
        else if (err.killed) reject(new Error(`stopped after ${timeout} ms`))
        else reject(new Error(stderr.trim().split("\n").pop() || err.message))
      },
    )
    child.stdin.on("error", () => {})   // Python ended before it read everything; the callback has the reason
    child.stdin.end(input)
  })
}

function logError(err: unknown): void {
  try {
    const dir = join(process.env.B12_DATA_DIR || join(homedir(), ".B12"), "memory-logs")
    mkdirSync(dir, { recursive: true })
    const reason = String(err).replace(/\s+/g, " ")
    appendFileSync(join(dir, "memory-errors.log"), `[${new Date().toISOString()}] OpenCode extraction: ${reason}\n`)
  } catch {}
}

/**
 * The whole statements in each text, found by the Python code that the other hooks use.
 * Never throws: when Python fails, every list is empty and the reason is in memory-errors.log.
 */
export async function extractStatements(texts: string[], timeout: number = 10_000): Promise<Statement[][]> {
  if (texts.length === 0) return []
  try {
    const lists = JSON.parse(await runPython(JSON.stringify({ texts }), timeout))
    if (lists?.length !== texts.length) throw new Error("unexpected output")
    return lists
  } catch (err) {
    logError(err)
    return texts.map(() => [])
  }
}
