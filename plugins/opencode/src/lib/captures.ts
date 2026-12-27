import { computeContentHash, isBusy, isRefusedAsForgotten, type B12Database, type StoreOptions } from "./db.js"
import { logError } from "./python.js"

// The statements of each session that the store has answered for: stored, or there already. Every turn offers all of
// the session again, and one that the user erased in the meantime must not come back.
const answered = new Map<string, Set<string>>()

/**
 * Stores what nobody asked to store, the first ones first, until `places` are new in the store. `text` is the
 * statement alone: its category can differ between the hooks. What fails is offered again the next time.
 */
export function storeCaptures(
  db: B12Database,
  sessionId: string,
  captures: Array<{ text: string; row: StoreOptions }>,
  places: number,
): void {
  const done = answered.get(sessionId) ?? new Set<string>()
  answered.set(sessionId, done)
  for (const { text, row } of captures) {
    if (places <= 0) break
    const key = computeContentHash(text)
    if (done.has(key)) continue
    try {
      if (!db.store({ ...row, keepExisting: true }).existed) places--
      done.add(key)
    } catch (err) {
      if (isRefusedAsForgotten(err)) break
      logError("store", err)
      if (isBusy(err)) break   // the next ones would wait as long
      places--   // a damaged store writes no more lines to the log than there are places
    }
  }
}
