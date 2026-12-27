import { connect } from "net";
import { spawn } from "node:child_process";
import { existsSync, statSync } from "node:fs";
import { join } from "node:path";

const _UID = process.getuid?.() ?? process.pid;
// The folder of the daemon and of all hooks. With another one OpenCode would start a second daemon and model.
const RUNTIME_DIR = process.env.B12_EMBED_RUNTIME_DIR || "/tmp";
const SOCKET_PATH = join(RUNTIME_DIR, `b12-embed-${_UID}.sock`);

const REQUEST_TIMEOUT = 4000;
const BATCH_TIMEOUT = 15000;
const BUFFER_SIZE = 1024 * 1024;

interface DaemonResponse {
  ok: boolean;
  error?: string;
  results?: Array<{ id: number; display: string; score: number }>;
  ranked_ids?: number[];
  embeddings?: string[];
  type?: string;
  confidence?: number;
  uptime?: number;
  requests_served?: number;
}

function disabled(): boolean {
  return process.env.B12_DISABLE_DAEMON === "1" || process.env.B12_DISABLE_DAEMON === "true";
}

function socketLooksSafe(): boolean {
  try {
    const st = statSync(SOCKET_PATH);
    const mode = st.mode & 0o777;
    if (st.uid !== _UID) return false;
    if ((mode & 0o077) !== 0) return false;
    return typeof st.isSocket === "function" ? st.isSocket() : true;
  } catch {
    return false;
  }
}

function socketRequest<T>(payload: object, timeout: number): Promise<T | null> {
  if (disabled() || !socketLooksSafe()) return Promise.resolve(null);
  return new Promise((resolve) => {
    const socket = connect(SOCKET_PATH);
    let buffer = Buffer.alloc(0);
    let settled = false;

    const timer = setTimeout(() => {
      settled = true;
      socket.destroy();
      resolve(null);
    }, timeout);

    socket.on("data", (data: Buffer) => {
      buffer = Buffer.concat([buffer, data]);
      if (buffer.length > BUFFER_SIZE) {
        settled = true;
        clearTimeout(timer);
        socket.destroy();
        resolve(null);
        return;
      }

      const nlIdx = buffer.indexOf(0x0a);
      if (nlIdx === -1) return;

      settled = true;
      clearTimeout(timer);
      socket.destroy();

      const line = buffer.subarray(0, nlIdx).toString("utf-8");
      try {
        resolve(JSON.parse(line) as T);
      } catch {
        resolve(null);
      }
    });

    socket.on("error", () => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        resolve(null);
      }
    });

    socket.on("close", () => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        resolve(null);
      }
    });

    socket.write(JSON.stringify(payload) + "\n");
  });
}

export async function health(): Promise<{
  alive: boolean;
  uptime?: number;
  requests_served?: number;
}> {
  const res = await socketRequest<DaemonResponse>(
    { op: "health" },
    REQUEST_TIMEOUT,
  );
  if (!res || !res.ok) return { alive: false };
  return {
    alive: true,
    uptime: res.uptime,
    requests_served: res.requests_served,
  };
}

export async function semanticSearch(
  query: string,
  dbPath: string,
  limit: number = 10,
): Promise<Array<{ id: number; display: string; score: number }>> {
  const res = await socketRequest<DaemonResponse>(
    { op: "semantic_search", query, db_path: dbPath, limit },
    BATCH_TIMEOUT,
  );
  if (!res?.ok || !Array.isArray(res.results)) return [];
  return res.results;
}

export async function rerank(
  query: string,
  dbPath: string,
  ids: number[],
): Promise<number[]> {
  const res = await socketRequest<DaemonResponse>(
    { op: "rerank", query, db_path: dbPath, ids },
    REQUEST_TIMEOUT,
  );
  if (!res?.ok || !Array.isArray(res.ranked_ids)) return [];
  return res.ranked_ids;
}

export async function classify(
  text: string,
): Promise<{ type: string; confidence: number } | null> {
  const res = await socketRequest<DaemonResponse>(
    { op: "classify", text },
    REQUEST_TIMEOUT,
  );
  if (!res?.ok || !res.type) return null;
  return { type: res.type, confidence: res.confidence ?? 0 };
}

/** A Python script that goes on by itself, also after OpenCode has ended. */
function background(python: string, script: string, args: string[] = []): void {
  if (!existsSync(python) || !existsSync(script)) return;
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) =>
    /^(PATH|HOME|TMPDIR|LANG|LC_.+|(B12|MCP|HF|XDG)_.+)$/.test(name) && !/KEY|TOKEN|SECRET|PASSWORD/.test(name)));
  spawn(python, [script, ...args], { detached: true, stdio: "ignore", env }).on("error", () => {}).unref();
}

/**
 * Starts the embed daemon when none answers, and fills in the vectors of what was stored without one, at most once an
 * hour. Nobody waits for either: the model takes seconds to load, and the first answer would have to wait as long.
 */
export async function startDaemon(python: string, scriptDir: string): Promise<void> {
  if (disabled()) return;
  if (!(await health()).alive) background(python, join(scriptDir, "embed_daemon.py"));
  background(python, join(scriptDir, "embedding_backfill.py"), ["--if-due", "3600", "--limit", "200", "--wait-daemon", "120", "--quiet"]);
}
