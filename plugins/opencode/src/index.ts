import { join, basename } from "path"
import { existsSync } from "fs"
import { homedir } from "os"
import { B12Database, getDbPath, sessionForgotten } from "./lib/db.js"
import { isTrustedB12PermissionTool } from "./lib/permission.js"
import { sessionStart } from "./hooks/session-start.js"
import * as daemon from "./lib/daemon.js"
import { messageRetrieval, shouldAttemptMessageRetrieval } from "./hooks/message-retrieval.js"
import { tagEnforce } from "./hooks/tag-enforce.js"
import { postTool } from "./hooks/post-tool.js"
import { preCompact } from "./hooks/pre-compact.js"
import { sessionEnd } from "./hooks/session-end.js"
import { logError } from "./lib/python.js"
import {
  createWorkingMemory,
  loadWorkingMemory,
  saveWorkingMemory,
  type WorkingMemory,
} from "./lib/state.js"
import { fetchSessionMessages, type SessionMessagesResponse } from "./lib/session-messages.js"

const DISPOSE_LIMIT_MS = 1000
const TITLE_PROMPT = /^\s*You are a title generator/   // of OpenCode's own agent that names a session
const B12_BASE = process.env.B12_DATA_DIR || join(homedir(), ".B12")

interface PluginContext {
  project: { path: string }
  client: {
    session: {
      messages: (opts: { path: { id: string } }) => Promise<SessionMessagesResponse>
    }
  }
  directory: string
  worktree: string
}

interface PluginState {
  db: B12Database | null
  workingMemory: WorkingMemory
  sessionId: string
  isFirstMessage: boolean
  currentSessionId: string | null
  stagingDir: string
}

const reported = new Set<string>()

/** For what can fail at every call: one line for each kind in a process, not one for each time. */
function logOnce(what: string, err: unknown): void {
  if (reported.has(what)) return
  reported.add(what)
  logError(what, err)
}

/** OpenCode ends the turn when a hook throws. */
function safe<A extends unknown[]>(name: string, hook: (...args: A) => Promise<void>): (...args: A) => Promise<void> {
  return async (...args) => {
    try {
      await hook(...args)
    } catch (err) {
      logOnce(name, err)
    }
  }
}

export const B12Plugin = async (ctx: PluginContext) => {
  const { client, directory } = ctx
  const dbPath = getDbPath()
  let db: B12Database | null = null

  function tryOpenDatabase(): B12Database | null {
    if (db) return db
    try {
      if (!existsSync(dbPath)) throw new Error(`${dbPath} does not exist; the B12 MCP server creates it`)
      db = new B12Database(dbPath)
    } catch (err) {
      logOnce("store", err)
    }
    return db
  }

  const projectName = basename(directory)
  const states = new Map<string, PluginState>()
  const postToolQueues = new Map<string, Promise<void>>()
  const unfinished = new Set<Promise<void>>()

  async function enqueuePostTool(sessionId: string | undefined, task: () => Promise<void>): Promise<void> {
    const key = sessionId || "default"
    const previous = postToolQueues.get(key) ?? Promise.resolve()
    const next = previous.catch(() => undefined).then(task)
    postToolQueues.set(key, next)
    try {
      await next
    } finally {
      if (postToolQueues.get(key) === next) {
        postToolQueues.delete(key)
      }
    }
  }

  async function getPluginState(openCodeSessionId?: string | null): Promise<PluginState> {
    const key = openCodeSessionId || "default"
    const currentDb = tryOpenDatabase()
    const existing = states.get(key)
    if (existing) {
      if (!existing.db && currentDb) existing.db = currentDb
      return existing
    }

    const safeKey = key.replace(/[^a-zA-Z0-9_.-]/g, "_").slice(0, 96) || "default"
    const sessionId = safeKey   // as OpenCode shows it: memory_forget looks for what the user reads there
    const stagingDir = join(B12_BASE, "memory-staging", projectName, safeKey)
    const loaded = await loadWorkingMemory(stagingDir)
    const workingMemory = loaded?.session_id === sessionId
      ? loaded
      : createWorkingMemory(sessionId)
    const state: PluginState = {
      db: currentDb,
      workingMemory,
      sessionId,
      isFirstMessage: !workingMemory.start_text_shown,
      currentSessionId: key,
      stagingDir,
    }
    states.set(key, state)
    return state
  }

  const afterTurn = safe("session end", async (sessionID: string | undefined) => {
    if (!sessionID) return
    const state = await getPluginState(sessionID)
    if (!state.db) return
    await sessionEnd(
      await fetchSessionMessages(client, sessionID),
      state.sessionId,
      projectName,
      directory,
      state.db,
    )
  })

  return {
    "experimental.chat.system.transform": safe("start text", async (
      input: { sessionID?: string; model: unknown },
      output: { system: string[] },
    ) => {
      // The first request of a session is the one for its title, and its model has no use for memories.
      if (!input.sessionID || TITLE_PROMPT.test(output.system[0] ?? "")) return
      const state = await getPluginState(input.sessionID)
      if (!state.isFirstMessage || !state.db) return
      state.isFirstMessage = false

      const context = await sessionStart(projectName, directory, state.db)
      if (context) output.system.push(context)
      state.workingMemory = { ...state.workingMemory, start_text_shown: true }   // for "opencode run --continue"
      if (!sessionForgotten(dbPath, state.sessionId)) await saveWorkingMemory(state.stagingDir, state.workingMemory)
    }),

    "permission.ask": safe("permission", async (
      input: { id: string; type: string; pattern?: string | string[]; title: string; metadata: Record<string, unknown> },
      output: { status: "ask" | "deny" | "allow" },
    ) => {
      if (isTrustedB12PermissionTool(input)) {
        output.status = "allow"
      }
    }),

    "chat.message": safe("prompt", async (
      input: { sessionID: string; agent?: string },
      output: {
        message: { id?: string; role: string; content?: string }
        parts: Array<{ id?: string; sessionID?: string; messageID?: string; type: string; text?: string; synthetic?: boolean }>
      },
    ) => {
      const state = await getPluginState(input.sessionID)
      if (!state.db) return

      const typed = output.parts.filter((p) => p.type === "text" && p.text && !p.synthetic)
      const userText = typed.map((p) => p.text!).join(" ").trim()
      if (!shouldAttemptMessageRetrieval(userText)) return

      const memoryContext = await messageRetrieval(
        userText, projectName, state.db, daemon, !sessionForgotten(dbPath, state.sessionId),
      )
      if (!memoryContext) return
      // OpenCode takes only ids that begin with "prt" and sorts the parts by them: this one comes last.
      // Synthetic parts reach the model and are not shown as something the user wrote.
      const last = output.parts[output.parts.length - 1]
      output.parts.push({
        id: `${last.id}b12`,
        sessionID: input.sessionID,
        messageID: last.messageID,
        type: "text",
        synthetic: true,
        text: memoryContext,
      })
    }),

    "tool.execute.before": safe("tags", async (
      input: { tool: string; sessionID: string; callID: string },
      output: { args: Record<string, unknown> },
    ) => {
      tagEnforce(input, output, projectName, "opencode")
    }),

    "tool.execute.after": safe("tool", async (
      input: {
        tool: string
        sessionID: string
        callID: string
        args: Record<string, unknown>
      },
      output: { title: string; output: string; metadata: unknown },
    ) => {
      await enqueuePostTool(input.sessionID, async () => {
        const state = await getPluginState(input.sessionID)
        if (!state.db || sessionForgotten(dbPath, state.sessionId)) return
        const result = await postTool(
          {
            tool: input.tool,
            args: input.args,
          },
          {
            args: output,
            result: output.output,
          },
          {
            db: state.db,
            project: projectName,
            cwd: directory,
            sessionId: state.sessionId,
            workingMemory: state.workingMemory,
            stagingDir: state.stagingDir,
          },
        )
        state.workingMemory = result.workingMemory
        if (result.surfaced) {
          output.output = output.output
            ? `${output.output}\n\n${result.surfaced}`
            : result.surfaced
          output.metadata = {
            ...(typeof output.metadata === "object" && output.metadata ? output.metadata : {}),
            b12SurfacedMemories: true,
          }
        }
      })
    }),

    "experimental.session.compacting": safe("compaction", async (
      input: { sessionID: string },
      output: { context: string[]; prompt?: string },
    ) => {
      const state = await getPluginState(input.sessionID)
      if (!state.db) return
      const msgs = await fetchSessionMessages(client, input.sessionID)
      const summary = await preCompact(
        msgs,
        state.sessionId,
        projectName,
        directory,
        state.db,
        state.workingMemory.modified_files,
      )
      if (summary) output.context.push(summary)
    }),

    event: async (input: {
      event: { type: string; properties?: Record<string, unknown> }
    }) => {
      if (input.event.type !== "session.idle") return
      const work = afterTurn(input.event.properties?.sessionID as string | undefined)
      unfinished.add(work)
      await work.finally(() => unfinished.delete(work))
    },

    // OpenCode does not wait for `event`, and "opencode run" ends right after the turn. It does wait for this.
    dispose: safe("end", async () => {
      let timer: ReturnType<typeof setTimeout>
      const late = new Promise<boolean>((resolve) => { timer = setTimeout(() => resolve(true), DISPOSE_LIMIT_MS) })
      const isLate = await Promise.race([Promise.all(unfinished).then(() => false), late])
      clearTimeout(timer!)
      if (isLate) throw new Error(`OpenCode ended before the last turn was stored (waited ${DISPOSE_LIMIT_MS} ms)`)
      db?.close()
      db = null
      states.clear()
    }),
  }
}

export default B12Plugin
