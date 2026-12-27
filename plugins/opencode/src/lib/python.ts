import { execFile } from "node:child_process"
import { appendFileSync, existsSync, mkdirSync } from "node:fs"
import { join } from "node:path"
import { homedir } from "os"
import { scrubSecrets } from "./scrubber.js"

/** What a script of the B12 hook directory prints. Rejects when it fails or takes longer than `timeout` ms. */
export function runPython(script: string, args: string[], input: string, timeout: number): Promise<string> {
  const hookDir = process.env.B12_HOOK_DIR || join(homedir(), ".B12", "hooks")
  const venvPython = join(homedir(), ".local", "b12-venv", "bin", "python3")
  const { PATH, HOME, B12_DISABLE_PII_SCRUB } = process.env
  return new Promise((resolve, reject) => {
    const child = execFile(
      existsSync(venvPython) ? venvPython : "python3",
      [join(hookDir, "scripts", script), ...args],
      { timeout, maxBuffer: Infinity, env: { PATH, HOME, B12_DISABLE_PII_SCRUB, PYTHONUTF8: "1" } },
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

/** One line in memory-errors.log. Never throws. */
export function logError(what: string, err: unknown): void {
  try {
    const dir = join(process.env.B12_DATA_DIR || join(homedir(), ".B12"), "memory-logs")
    mkdirSync(dir, { recursive: true })
    const reason = scrubSecrets(String(err)).replace(/\s+/g, " ")
    appendFileSync(join(dir, "memory-errors.log"), `[${new Date().toISOString()}] OpenCode ${what}: ${reason}\n`)
  } catch {}
}
