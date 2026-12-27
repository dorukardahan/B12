import { logError, runPython } from "./python.js"

export interface Statement {
  content: string
  category: string
  score: number
}

const known = new Map<string, Statement[]>()   // every turn asks for all replies of the session again

/**
 * The whole statements in each text, found by the Python code that the other hooks use.
 * Never throws: when Python fails, the lists of new texts are empty and the reason is in memory-errors.log.
 */
export async function extractStatements(texts: string[], timeout: number = 10_000): Promise<Statement[][]> {
  // A session that is opened again may have thousands: the latest ones now, the rest in the next turns.
  const fresh = [...new Set(texts)].filter((text) => !known.has(text)).slice(-1000)
  if (fresh.length > 0) {
    try {
      const lists = JSON.parse(await runPython("opencode_extract.py", [], JSON.stringify({ texts: fresh }), timeout))
      if (lists?.length !== fresh.length) throw new Error("unexpected output")
      fresh.forEach((text, i) => known.set(text, lists[i]))
    } catch (err) {
      logError("extraction", err)
    }
  }
  return texts.map((text) => known.get(text) ?? [])
}
