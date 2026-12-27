import { logError, runPython } from "./python.js"

export interface Statement {
  content: string
  category: string
  score: number
}

// The names under which both hooks store these kinds.
const STORED_AS: Record<string, Pick<Statement, "category" | "score">> = {
  implicit_decision: { category: "decision", score: 8 },
  tool_pref: { category: "preference", score: 9 },
}

// What Python reads in about half a second. "opencode run" ends a second after the turn, and with it what is not done.
const MAX_CHARS = 150_000

const known = new Map<string, Statement[]>()   // every turn asks for all replies of the session again
const failed = new Map<string, number>()

/**
 * The whole statements in each text, found by the Python code that the other hooks use.
 * Never throws: when Python fails, the lists of new texts are empty and the reason is in memory-errors.log.
 */
export async function extractStatements(texts: string[], timeout: number = 10_000): Promise<Statement[][]> {
  // A session that is opened again may have thousands: the latest ones now, the rest in the next turns.
  const fresh: string[] = []
  let room = MAX_CHARS
  for (const text of [...new Set(texts)].reverse()) {
    if (known.has(text)) continue
    const size = Math.min(text.length, 100_000)   // more of one reply is not read
    if (fresh.length === 1000 || (fresh.length > 0 && size > room)) break
    fresh.unshift(text)
    room -= size
  }
  if (fresh.length > 0) {
    try {
      const lists: Statement[][] = JSON.parse(await runPython("opencode_extract.py", [], JSON.stringify({ texts: fresh }), timeout))
      if (lists?.length !== fresh.length) throw new Error("unexpected output")
      fresh.forEach((text, i) => known.set(text, lists[i].map((found) => ({ ...found, ...STORED_AS[found.category] }))))
    } catch (err) {
      logError("extraction", err)
      for (const text of fresh) {   // not a third time: the same text may be what Python cannot read in time
        failed.set(text, (failed.get(text) ?? 0) + 1)
        if (failed.get(text) === 2) known.set(text, [])
      }
    }
  }
  return texts.map((text) => known.get(text) ?? [])
}
