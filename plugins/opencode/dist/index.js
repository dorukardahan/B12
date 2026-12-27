// @bun
var __defProp = Object.defineProperty;
var __returnValue = (v) => v;
function __exportSetter(name, newValue) {
  this[name] = __returnValue.bind(null, newValue);
}
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, {
      get: all[name],
      enumerable: true,
      configurable: true,
      set: __exportSetter.bind(all, name)
    });
};

// src/index.ts
import { join as join11, basename as basename4 } from "path";
import { randomUUID as randomUUID3 } from "crypto";
import { existsSync as existsSync8 } from "fs";
import { homedir as homedir10 } from "os";

// src/lib/db.ts
import Database from "better-sqlite3";

// src/lib/search-mode.ts
function effectiveSearchMode(mode) {
  return mode === "exact" ? "exact" : "hybrid";
}

// src/lib/scrubber.ts
var IMPORTANCE_BASELINE = 0.5;
var PATTERNS = [
  { label: "anthropic", re: /\bsk-ant-[A-Za-z0-9_\-]{40,}\b/g },
  { label: "openai_project", re: /\bsk-proj-[A-Za-z0-9_\-]{40,}\b/g },
  { label: "github_pat", re: /\bghp_[A-Za-z0-9]{36,}\b/g },
  { label: "github_fg", re: /\bgithub_pat_[A-Za-z0-9_]{50,}\b/g },
  { label: "slack_bot", re: /\bxoxb-[0-9]{10,}-[0-9]{10,}-[A-Za-z0-9]{20,}\b/g },
  { label: "openai", re: /\bsk-[A-Za-z0-9]{40,}\b/g },
  { label: "aws_access", re: /\b(?:AKIA|ASIA)[A-Z0-9]{16}\b/g },
  {
    label: "aws_secret",
    re: /aws[_\-]?secret[_\-]?(?:access[_\-]?)?key\s*[=:]\s*['"]?([A-Za-z0-9/+=]{40})['"]?/gi
  },
  { label: "bearer", re: /\bBearer\s+[A-Za-z0-9_\-.]{20,}\b/gi },
  { label: "jwt", re: /\beyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b/g },
  { label: "google_api", re: /\bAIza[A-Za-z0-9_\-]{35}\b/g },
  { label: "stripe", re: /\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b/g },
  {
    label: "pem_private_key",
    re: /-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----(?:[^-]|-(?!----))*(?:-----END (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----)?/g
  },
  {
    label: "db_uri",
    re: /\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?):\/\/[^:\s/@]+:[^@\s/]+@[^\s'"]+/g
  },
  {
    label: "generic",
    re: /(?<![A-Za-z0-9_])(api[_\-]?key|password|passwd|secret|token|parola|\u015F[i\u0130]fre|s[i\u0130]fre|g[i\u0130]zl[i\u0130][_\- ]?anahtar)[`*'"]*\s*[=:][\s`*'"]*([A-Za-z0-9_\-+=/.]{12,})['"]?/gi
  }
];
var VALUE_GROUP = { aws_secret: 1, generic: 2 };
function scrubDisabled() {
  const v = typeof process !== "undefined" && process.env && process.env.B12_DISABLE_PII_SCRUB || "";
  return ["1", "true", "yes"].includes(String(v).toLowerCase());
}
function scrubSecrets(content) {
  if (!content)
    return content;
  if (scrubDisabled())
    return content;
  let out = content;
  for (const { label, re } of PATTERNS) {
    const valueGroup = VALUE_GROUP[label];
    out = out.replace(re, (match, ...rest) => {
      if (valueGroup) {
        const value = rest[valueGroup - 1];
        if (value) {
          const vStart = match.indexOf(value);
          if (vStart >= 0)
            return match.slice(0, vStart) + `[REDACTED:${label}]`;
        }
      }
      return `[REDACTED:${label}]`;
    });
  }
  return out;
}
function isSecret(content) {
  if (!content)
    return false;
  if (content.includes("[REDACTED:"))
    return true;
  for (const { re } of PATTERNS) {
    re.lastIndex = 0;
    const hit = re.test(content);
    re.lastIndex = 0;
    if (hit)
      return true;
  }
  return false;
}

// src/lib/db.ts
import { createHash } from "crypto";
import { homedir } from "os";
import { join } from "path";
import { platform } from "process";
import { existsSync, mkdirSync, readFileSync, appendFileSync } from "fs";
function getDbPath() {
  const home = homedir();
  if (platform === "darwin") {
    return join(home, "Library", "Application Support", "mcp-memory", "sqlite_vec.db");
  }
  if (platform === "win32") {
    return join(home, "AppData", "Local", "mcp-memory", "sqlite_vec.db");
  }
  return join(home, ".local", "share", "mcp-memory", "sqlite_vec.db");
}
function computeContentHash(content) {
  return createHash("sha256").update(content.trim().toLowerCase()).digest("hex");
}
function normalizeTags(tags) {
  if (tags == null)
    return "";
  if (Array.isArray(tags))
    return tags.filter((t) => t).join(",");
  return String(tags);
}
function escapeLike(value) {
  return value.replace(/\\/g, "\\\\").replace(/%/g, "\\%").replace(/_/g, "\\_");
}
function tagPredicate(column) {
  const normalized = `replace(replace(COALESCE(${column}, ''), ', ', ','), ' ,', ',')`;
  return `(',' || ${normalized} || ',') LIKE ? ESCAPE '\\'`;
}
function tagParam(tag) {
  return `%,${escapeLike(tag.trim())},%`;
}
function nowTs() {
  const ts = Math.floor(Date.now() / 1000);
  const iso = new Date(ts * 1000).toISOString();
  return [ts, iso];
}
function isExpiredValidUntil(value) {
  if (!value)
    return false;
  const ts = Date.parse(value);
  return !Number.isNaN(ts) && ts <= Date.now();
}
function activeValidUntilPredicate(column = "valid_until") {
  return `(${column} IS NULL OR datetime(${column}) > datetime('now'))`;
}
function validateMetadata(value) {
  if (value == null)
    return "{}";
  if (typeof value === "object")
    return JSON.stringify(value);
  if (typeof value === "string") {
    const s = value.trim();
    if (!s)
      return "{}";
    try {
      JSON.parse(s);
      return s;
    } catch {
      return "{}";
    }
  }
  try {
    return JSON.stringify(value);
  } catch {
    return "{}";
  }
}
function numEnv(name, dflt) {
  const v = Number(process.env[name] ?? dflt);
  return Number.isFinite(v) ? v : dflt;
}
var AGING_ALPHA = numEnv("B12_AGING_ALPHA", 4);
var WEIGHTS = {
  decay: numEnv("B12_WEIGHT_DECAY", 0.25),
  importance: numEnv("B12_WEIGHT_IMPORTANCE", 0.25),
  relevance: numEnv("B12_WEIGHT_RELEVANCE", 0.4),
  strength: numEnv("B12_WEIGHT_STRENGTH", 0.1)
};
function unifiedScore(row, relevance) {
  const nowTs2 = Math.floor(Date.now() / 1000);
  const accessed = row.last_accessed_at ?? row.created_at ?? nowTs2;
  const ageDays = Math.max((nowTs2 - accessed) / 86400, 0.001);
  let strength = row.strength ?? 1;
  if (strength <= 0)
    strength = 0.01;
  let meta = {};
  try {
    meta = JSON.parse(row.metadata || "{}");
  } catch {}
  const rawImportance = meta.importance_score;
  const raw = typeof rawImportance === "number" && Number.isFinite(rawImportance) ? rawImportance : 0.5;
  const importance = Math.max(0, Math.min(raw >= 1 ? raw / 2 : raw, 1));
  const effStability = strength * (1 + AGING_ALPHA * importance);
  const decay = Math.max(1 / (1 + ageDays / (9 * effStability)), 0.01);
  const strengthScore = Math.min(strength / 5, 1);
  return WEIGHTS.decay * decay + WEIGHTS.importance * importance + WEIGHTS.relevance * relevance + WEIGHTS.strength * strengthScore;
}
function formatMemory(row, score) {
  const parts = [
    `[${row.memory_type || "general"}] ${row.content.slice(0, 500)}`
  ];
  if (row.tags)
    parts.push(`  Tags: ${row.tags}`);
  parts.push(`  Hash: ${row.content_hash}  Created: ${row.created_at_iso || "?"}`);
  if (score !== undefined)
    parts.push(`  Score: ${score.toFixed(3)}`);
  return parts.join(`
`);
}

class B12Database {
  db;
  constructor(dbPath) {
    const path = dbPath || getDbPath();
    const dir = join(path, "..");
    if (!existsSync(dir))
      mkdirSync(dir, { recursive: true });
    this.db = new Database(path, { timeout: 30000 });
    this.db.pragma("journal_mode = WAL");
    this.db.pragma("busy_timeout = 30000");
    this.db.pragma("wal_autocheckpoint = 100");
  }
  close() {
    this.db.close();
  }
  get raw() {
    return this.db;
  }
  store(options) {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const result = this.storeLocked(options);
      this.db.exec("COMMIT");
      return result;
    } catch (err) {
      try {
        this.db.exec("ROLLBACK");
      } catch {}
      throw err;
    }
  }
  storeLocked(options) {
    const { valid_until } = options;
    const secret = isSecret(options.content);
    const content = scrubSecrets(options.content);
    const tags = normalizeTags(options.tags);
    const requestedMemoryType = options.memory_type;
    const memoryType = requestedMemoryType || "general";
    const contentHash = computeContentHash(content);
    const [ts, iso] = nowTs();
    const defaultMeta = {
      quality_score: 0.5,
      quality_provider: "implicit",
      access_count: 0,
      source_type: "user",
      credibility: 1
    };
    const explicitMeta = { ...options.metadata || {} };
    if (secret)
      explicitMeta.importance_score = IMPORTANCE_BASELINE;
    const metaJson = validateMetadata({ ...defaultMeta, ...explicitMeta });
    const existing = this.db.prepare("SELECT id, deleted_at, tags, metadata, valid_until FROM memories WHERE content_hash = ?").get(contentHash);
    if (existing && existing.deleted_at !== null) {
      this.db.prepare(`UPDATE memories SET deleted_at = NULL, strength = 1.0,
           tags = ?, memory_type = ?, metadata = ?,
           updated_at = ?, updated_at_iso = ?, valid_until = ?
           WHERE content_hash = ?`).run(tags, memoryType, metaJson, ts, iso, valid_until ?? null, contentHash);
    } else if (existing) {
      const mergedTags = normalizeTags(Array.from(new Set([
        ...normalizeTags(existing.tags).split(","),
        ...tags.split(",")
      ])));
      let existingMeta = {};
      try {
        existingMeta = existing.metadata ? JSON.parse(existing.metadata) : {};
      } catch {}
      const mergedMeta = validateMetadata({ ...defaultMeta, ...existingMeta, ...explicitMeta });
      const nextValidUntil = valid_until !== undefined ? valid_until : isExpiredValidUntil(existing.valid_until) ? null : existing.valid_until ?? null;
      this.db.prepare(`UPDATE memories SET tags = ?, metadata = ?,
           memory_type = COALESCE(?, memory_type),
           updated_at = ?, updated_at_iso = ?, valid_until = ?
           WHERE content_hash = ?`).run(mergedTags, mergedMeta, requestedMemoryType ?? null, ts, iso, nextValidUntil, contentHash);
    } else {
      this.db.prepare(`INSERT OR IGNORE INTO memories
           (content_hash, content, tags, memory_type, metadata,
            strength, created_at, created_at_iso, updated_at, updated_at_iso,
            valid_until)
           VALUES (?, ?, ?, ?, ?, 1.0, ?, ?, ?, ?, ?)`).run(contentHash, content, tags, memoryType, metaJson, ts, iso, ts, iso, valid_until ?? null);
    }
    const row = this.db.prepare("SELECT id FROM memories WHERE content_hash = ?").get(contentHash);
    if (!row) {
      throw new Error("memory store failed: row was not created");
    }
    if (row && options.embedding)
      this.storeEmbedding(row.id, options.embedding);
    return { hash: contentHash, id: row.id };
  }
  storeEmbedding(memoryId, embedding) {
    const blob = typeof embedding === "string" ? Buffer.from(embedding, "base64") : embedding;
    try {
      const exists = this.db.prepare("SELECT 1 FROM memory_embeddings WHERE rowid = ? LIMIT 1").get(memoryId);
      if (exists) {
        this.db.prepare("UPDATE memory_embeddings SET content_embedding = ? WHERE rowid = ?").run(blob, memoryId);
      } else {
        this.db.prepare("INSERT INTO memory_embeddings (rowid, content_embedding) VALUES (?, ?)").run(memoryId, blob);
      }
    } catch {}
  }
  search(options = {}) {
    const {
      query = "",
      mode = "hybrid",
      limit = 10,
      stemmed = false,
      maxResponseChars = 40000
    } = options;
    const boost = options.boost ?? true;
    const tagList = normalizeTags(options.tags).split(",").map((t) => t.trim()).filter(Boolean);
    const wheres = [
      "m.deleted_at IS NULL",
      activeValidUntilPredicate("m.valid_until")
    ];
    const params = [];
    for (const t of tagList) {
      wheres.push(tagPredicate("m.tags"));
      params.push(tagParam(t));
    }
    if (options.after) {
      const ts = Math.floor(new Date(options.after).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at >= ?");
        params.push(ts);
      }
    }
    if (options.before) {
      const ts = Math.floor(new Date(options.before).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at <= ?");
        params.push(ts);
      }
    }
    const whereSql = wheres.join(" AND ");
    const results = new Map;
    const searchMode = effectiveSearchMode(mode);
    if (searchMode === "exact" && query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE m.content LIKE ? ESCAPE '\\' AND ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(`%${escapeLike(query)}%`, ...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: unifiedScore(r, 0.9) });
      }
    }
    if (searchMode === "hybrid" && query) {
      const ftsTable = stemmed ? "memory_fts_stemmed" : "memory_content_fts";
      for (const ftsAttempt of ["phrase", "or"]) {
        try {
          let ftsQuery;
          if (ftsAttempt === "phrase") {
            ftsQuery = '"' + query.replace(/"/g, '""') + '"';
          } else {
            const words = query.split(/\s+/).map((w) => w.trim()).filter((w) => w.length >= (stemmed ? 2 : 3));
            if (!words.length)
              break;
            ftsQuery = words.map((w) => '"' + w.replace(/"/g, '""') + '"').join(" OR ");
          }
          const ftsRows = this.db.prepare(`SELECT m.*, rank
               FROM ${ftsTable} fts
               JOIN memories m ON m.id = fts.rowid
               WHERE fts.content MATCH ? AND ${whereSql}
               ORDER BY rank LIMIT ?`).all(ftsQuery, ...params, limit);
          for (const r of ftsRows) {
            const bonus = ftsAttempt === "phrase" ? 0.1 : 0;
            const rawRelevance = Math.min(Math.abs(r.rank) / 20, 1) + bonus;
            const score = unifiedScore(r, rawRelevance);
            const existing = results.get(r.content_hash);
            if (!existing || existing.score < score) {
              results.set(r.content_hash, { row: r, score });
            }
          }
        } catch {
          continue;
        }
      }
    }
    if (!query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: 0.5 });
      }
    }
    const sorted = [...results.values()].sort((a, b) => b.score - a.score).slice(0, limit);
    if (boost && query && sorted.length > 0) {
      this.boostStrength(sorted.map((s) => s.row.id));
    }
    return sorted.map(({ row, score }) => ({
      id: row.id,
      display: `[${row.memory_type || "general"}] ${row.content.slice(0, 300).replace(/\n/g, " ")}`,
      score
    }));
  }
  searchFormatted(options = {}) {
    const { limit = 10, maxResponseChars = 40000 } = options;
    const boost = options.boost ?? true;
    const tagList = normalizeTags(options.tags).split(",").map((t) => t.trim()).filter(Boolean);
    const wheres = [
      "m.deleted_at IS NULL",
      activeValidUntilPredicate("m.valid_until")
    ];
    const params = [];
    for (const t of tagList) {
      wheres.push(tagPredicate("m.tags"));
      params.push(tagParam(t));
    }
    if (options.after) {
      const ts = Math.floor(new Date(options.after).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at >= ?");
        params.push(ts);
      }
    }
    if (options.before) {
      const ts = Math.floor(new Date(options.before).getTime() / 1000);
      if (!isNaN(ts)) {
        wheres.push("m.created_at <= ?");
        params.push(ts);
      }
    }
    const whereSql = wheres.join(" AND ");
    const results = new Map;
    const query = options.query || "";
    const mode = effectiveSearchMode(options.mode || "hybrid");
    const stemmed = options.stemmed ?? false;
    if (mode === "exact" && query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE m.content LIKE ? ESCAPE '\\' AND ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(`%${escapeLike(query)}%`, ...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: unifiedScore(r, 0.9) });
      }
    }
    if (mode === "hybrid" && query) {
      const ftsTable = stemmed ? "memory_fts_stemmed" : "memory_content_fts";
      for (const ftsAttempt of ["phrase", "or"]) {
        try {
          let ftsQuery;
          if (ftsAttempt === "phrase") {
            ftsQuery = '"' + query.replace(/"/g, '""') + '"';
          } else {
            const words = query.split(/\s+/).map((w) => w.trim()).filter((w) => w.length >= (stemmed ? 2 : 3));
            if (!words.length)
              break;
            ftsQuery = words.map((w) => '"' + w.replace(/"/g, '""') + '"').join(" OR ");
          }
          const ftsRows = this.db.prepare(`SELECT m.*, rank
               FROM ${ftsTable} fts
               JOIN memories m ON m.id = fts.rowid
               WHERE fts.content MATCH ? AND ${whereSql}
               ORDER BY rank LIMIT ?`).all(ftsQuery, ...params, limit);
          for (const r of ftsRows) {
            const bonus = ftsAttempt === "phrase" ? 0.1 : 0;
            const rawRel = Math.min(Math.abs(r.rank) / 20, 1) + bonus;
            const score = unifiedScore(r, rawRel);
            const existing = results.get(r.content_hash);
            if (!existing || existing.score < score) {
              results.set(r.content_hash, { row: r, score });
            }
          }
        } catch {
          continue;
        }
      }
    }
    if (!query) {
      const rows = this.db.prepare(`SELECT * FROM memories m
           WHERE ${whereSql}
           ORDER BY m.created_at DESC LIMIT ?`).all(...params, limit);
      for (const r of rows) {
        results.set(r.content_hash, { row: r, score: 0.5 });
      }
    }
    const sorted = [...results.values()].sort((a, b) => b.score - a.score).slice(0, limit);
    if (boost && query && sorted.length > 0) {
      this.boostStrength(sorted.map((s) => s.row.id));
    }
    if (!sorted.length)
      return "No memories found.";
    const outputParts = [`Found ${sorted.length} memories:
`];
    let totalChars = 0;
    for (const { row, score } of sorted) {
      const entry = formatMemory(row, score) + `
`;
      if (totalChars + entry.length > maxResponseChars) {
        outputParts.push(`
... truncated (${sorted.length} total)`);
        break;
      }
      outputParts.push(entry);
      totalChars += entry.length;
    }
    return outputParts.join(`
`);
  }
  getByTags(tags, limit = 10) {
    const tagList = normalizeTags(tags).split(",").map((t) => t.trim()).filter(Boolean);
    if (!tagList.length)
      return [];
    const wheres = [
      "deleted_at IS NULL",
      activeValidUntilPredicate("valid_until")
    ];
    const params = [];
    for (const t of tagList) {
      wheres.push(tagPredicate("tags"));
      params.push(tagParam(t));
    }
    return this.db.prepare(`SELECT * FROM memories
         WHERE ${wheres.join(" AND ")}
         ORDER BY created_at DESC LIMIT ?`).all(...params, limit);
  }
  filterSearchResultsByTags(results, tags) {
    if (!results.length)
      return [];
    const tagList = normalizeTags(tags).split(",").map((t) => t.trim()).filter(Boolean);
    if (!tagList.length)
      return results;
    const ids = results.map((r) => r.id);
    const idPlaceholders = ids.map(() => "?").join(",");
    const wheres = [
      `id IN (${idPlaceholders})`,
      "deleted_at IS NULL",
      activeValidUntilPredicate("valid_until")
    ];
    const params = [...ids];
    for (const tag of tagList) {
      wheres.push(tagPredicate("tags"));
      params.push(tagParam(tag));
    }
    const rows = this.db.prepare(`SELECT id FROM memories WHERE ${wheres.join(" AND ")}`).all(...params);
    const allowed = new Set(rows.map((row) => row.id));
    return results.filter((result) => allowed.has(result.id));
  }
  getUniversalKnowledge(limit = 5) {
    return this.db.prepare(`SELECT * FROM memories
           WHERE deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}
           AND (tags NOT LIKE '%proj:%' OR tags IS NULL OR tags = '')
           AND (memory_type IS NULL OR memory_type NOT IN ('session_summary', 'progress'))
         ORDER BY max(min(CASE WHEN json_valid(metadata) AND json_type(metadata, '$.importance_score') IN ('integer','real') THEN (CASE WHEN json_extract(metadata, '$.importance_score') >= 1.0 THEN json_extract(metadata, '$.importance_score') / 2.0 ELSE json_extract(metadata, '$.importance_score') END) ELSE 0.50 END, 1.0), 0.0)
                  * COALESCE(strength, 1.0) DESC
         LIMIT ?`).all(limit);
  }
  getByHash(contentHash) {
    return this.db.prepare(`SELECT * FROM memories
         WHERE content_hash = ? AND deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}`).get(contentHash);
  }
  getById(id) {
    return this.db.prepare(`SELECT * FROM memories
         WHERE id = ? AND deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}`).get(id);
  }
  update(contentHash, updates) {
    const row = this.db.prepare("SELECT * FROM memories WHERE content_hash = ? AND deleted_at IS NULL").get(contentHash);
    if (!row)
      return false;
    const protectedFields = new Set(["content", "content_hash", "embedding", "id"]);
    for (const key of Object.keys(updates)) {
      if (protectedFields.has(key))
        return false;
    }
    const sets = [];
    const vals = [];
    if (updates.tags !== undefined) {
      sets.push("tags = ?");
      vals.push(normalizeTags(updates.tags));
    }
    if (updates.memory_type !== undefined) {
      sets.push("memory_type = ?");
      vals.push(updates.memory_type);
    }
    if (updates.metadata !== undefined) {
      let existing = {};
      try {
        existing = JSON.parse(row.metadata || "{}");
      } catch {}
      Object.assign(existing, updates.metadata);
      sets.push("metadata = ?");
      vals.push(validateMetadata(existing));
    }
    if (updates.strength !== undefined) {
      sets.push("strength = ?");
      vals.push(Math.max(0.3, Math.min(5, updates.strength)));
    }
    if (updates.valid_until !== undefined) {
      sets.push("valid_until = ?");
      vals.push(updates.valid_until);
    }
    if (updates.deleted_at !== undefined) {
      sets.push("deleted_at = ?");
      vals.push(updates.deleted_at);
    }
    if (!sets.length)
      return false;
    const [ts, iso] = nowTs();
    sets.push("updated_at = ?");
    vals.push(ts);
    sets.push("updated_at_iso = ?");
    vals.push(iso);
    vals.push(contentHash);
    this.db.prepare(`UPDATE memories SET ${sets.join(", ")} WHERE content_hash = ?`).run(...vals);
    return true;
  }
  rateQuality(contentHash, rating, feedback) {
    const row = this.db.prepare("SELECT metadata FROM memories WHERE content_hash = ? AND deleted_at IS NULL").get(contentHash);
    if (!row)
      return null;
    let meta = {};
    try {
      meta = JSON.parse(row.metadata || "{}");
    } catch {}
    const userScore = { "1": 1, "0": 0.5, "-1": 0 };
    const parsedExisting = Number(meta.quality_score);
    const existing = Number.isFinite(parsedExisting) ? parsedExisting : 0.5;
    const newScore = Math.round((0.6 * (userScore[rating] ?? 0.5) + 0.4 * existing) * 1e4) / 1e4;
    meta.quality_score = newScore;
    meta.quality_provider = "user";
    if (feedback)
      meta.quality_feedback = feedback;
    const [ts, iso] = nowTs();
    this.db.prepare("UPDATE memories SET metadata = ?, updated_at = ?, updated_at_iso = ? WHERE content_hash = ?").run(JSON.stringify(meta), ts, iso, contentHash);
    return newScore;
  }
  boostStrength(ids) {
    if (!ids.length)
      return;
    const nowTs2 = Math.floor(Date.now() / 1000);
    const stmt = this.db.prepare(`UPDATE memories
       SET strength = min(COALESCE(strength, 1.0) + 0.2, 5.0),
           last_accessed_at = ?,
           metadata = json_set(COALESCE(metadata, '{}'),
             '$.access_count',
             COALESCE(CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.access_count') END, 0) + 1)
       WHERE id = ?`);
    const tx = this.db.transaction((ids2) => {
      for (const id of ids2) {
        try {
          stmt.run(nowTs2, id);
        } catch {}
      }
    });
    tx(ids);
  }
  boostStrengthFSRS(ids) {
    if (!ids.length)
      return;
    const nowTs2 = Math.floor(Date.now() / 1000);
    const selectStmt = this.db.prepare("SELECT strength, difficulty, due_date, metadata FROM memories WHERE id = ?");
    const updateStmt = this.db.prepare(`UPDATE memories
       SET strength = ?, difficulty = ?, due_date = ?,
           last_accessed_at = unixepoch('now'),
           metadata = ?
       WHERE id = ?`);
    const tx = this.db.transaction((ids2) => {
      for (const id of ids2) {
        const row = selectStmt.get(id);
        if (!row)
          continue;
        const strength = row.strength || 1;
        const difficulty = row.difficulty || 5;
        let accessCount = 0;
        try {
          const meta2 = JSON.parse(row.metadata || "{}");
          accessCount = Number(meta2.access_count) || 0;
        } catch {}
        const newStrength = Math.min(strength + 0.2, 5);
        let meta = {};
        try {
          meta = JSON.parse(row.metadata || "{}");
        } catch {}
        meta.access_count = accessCount + 1;
        updateStmt.run(newStrength, difficulty, row.due_date, JSON.stringify(meta), id);
      }
    });
    tx(ids);
  }
  getSessionContext(projectName) {
    const nowTs2 = Math.floor(Date.now() / 1000);
    const result = {
      projectMemories: [],
      universalMemories: [],
      lastSessionSummary: null,
      userProfile: null
    };
    if (projectName) {
      const projRows = this.db.prepare(`SELECT id, content, memory_type, tags, metadata, strength
           FROM memories
           WHERE deleted_at IS NULL
             AND ${activeValidUntilPredicate("valid_until")}
             AND ${tagPredicate("tags")}
             AND (memory_type IS NULL OR memory_type NOT IN ('session_summary', 'progress'))
           ORDER BY max(min(CASE WHEN json_valid(metadata) AND json_type(metadata, '$.importance_score') IN ('integer','real') THEN (CASE WHEN json_extract(metadata, '$.importance_score') >= 1.0 THEN json_extract(metadata, '$.importance_score') / 2.0 ELSE json_extract(metadata, '$.importance_score') END) ELSE 0.50 END, 1.0), 0.0)
                    * COALESCE(strength, 1.0) DESC
           LIMIT 3`).all(tagParam(`proj:${projectName}`));
      result.projectMemories = projRows.map((m) => ({
        content: m.content.slice(0, 300),
        memory_type: m.memory_type || "general"
      }));
      if (projRows.length > 0) {
        const boostIds = projRows.map((m) => m.id);
        this.boostStrength(boostIds);
      }
    }
    const universalRows = this.db.prepare(`SELECT content, memory_type FROM memories
         WHERE deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}
           AND (tags NOT LIKE '%proj:%' OR tags IS NULL OR tags = '')
           AND (memory_type IS NULL OR memory_type NOT IN ('session_summary', 'progress'))
         ORDER BY max(min(CASE WHEN json_valid(metadata) AND json_type(metadata, '$.importance_score') IN ('integer','real') THEN (CASE WHEN json_extract(metadata, '$.importance_score') >= 1.0 THEN json_extract(metadata, '$.importance_score') / 2.0 ELSE json_extract(metadata, '$.importance_score') END) ELSE 0.50 END, 1.0), 0.0)
                  * COALESCE(strength, 1.0) DESC
         LIMIT 2`).all();
    result.universalMemories = universalRows.map((m) => ({
      content: m.content.slice(0, 300),
      memory_type: m.memory_type || "general"
    }));
    if (projectName) {
      const summaryRow = this.db.prepare(`SELECT content FROM memories
             WHERE memory_type = 'session_summary'
             AND deleted_at IS NULL
             AND ${tagPredicate("tags")}
           ORDER BY created_at DESC LIMIT 1`).get(tagParam(`proj:${projectName}`));
      if (summaryRow) {
        result.lastSessionSummary = summaryRow.content.slice(0, 800);
      }
    }
    const profilePath = join(process.env.B12_DATA_DIR || join(homedir(), ".B12"), "user-profile.md");
    if (existsSync(profilePath)) {
      try {
        const profile = readFileSync(profilePath, "utf-8").trim();
        if (profile)
          result.userProfile = profile.slice(0, 500);
      } catch {}
    }
    return result;
  }
  getContentGuardrails() {
    const rows = this.db.prepare(`SELECT content FROM memories
         WHERE deleted_at IS NULL
           AND ${activeValidUntilPredicate("valid_until")}
           AND memory_type = 'guardrail'
         ORDER BY COALESCE(strength, 1.0) DESC`).all();
    return rows.map((r) => r.content);
  }
  expandGraph(ids, excludeIds = [], limit = 2) {
    if (!ids.length)
      return [];
    const topIds = ids.slice(0, 3);
    const allIds = ids.length > 0 ? ids : topIds;
    const topPlaceholders = topIds.map(() => "?").join(",");
    const allPlaceholders = allIds.map(() => "?").join(",");
    const rows = this.db.prepare(`SELECT DISTINCT m2.id,
                '[' || COALESCE(m2.memory_type, 'general') || '] ' || replace(substr(m2.content, 1, 200), char(10), ' ') as display,
                edges.similarity
         FROM (
           SELECT mg.target_hash AS neighbor_hash, mg.similarity
           FROM memory_graph mg
           JOIN memories m ON m.content_hash = mg.source_hash
           WHERE m.id IN (${topPlaceholders})
             AND mg.relationship_type IN ('related', 'supports')
             AND mg.similarity > 0.6
           UNION
           SELECT mg.source_hash AS neighbor_hash, mg.similarity
           FROM memory_graph mg
           JOIN memories m ON m.content_hash = mg.target_hash
           WHERE m.id IN (${topPlaceholders})
             AND mg.relationship_type IN ('related', 'supports')
             AND mg.similarity > 0.6
         ) edges
         JOIN memories m2 ON m2.content_hash = edges.neighbor_hash
         WHERE m2.id NOT IN (${allPlaceholders})
           AND m2.deleted_at IS NULL
           AND (m2.memory_type IS NULL OR m2.memory_type NOT IN ('session_summary', 'progress'))
           AND (m2.tags IS NULL OR m2.tags NOT LIKE '%session-summary%')
         ORDER BY edges.similarity DESC
         LIMIT ?`).all(...topIds, ...topIds, ...allIds, limit);
    return rows.map((r) => ({
      id: r.id,
      display: r.display,
      score: r.similarity
    }));
  }
  getGraphNeighbors(contentHash) {
    return this.db.prepare(`SELECT * FROM memory_graph
         WHERE source_hash = ? OR target_hash = ?
         ORDER BY similarity DESC`).all(contentHash, contentHash);
  }
  logFeedback(feedbackDir, data) {
    if (!existsSync(feedbackDir))
      mkdirSync(feedbackDir, { recursive: true });
    const feedbackFile = join(feedbackDir, "feedback.jsonl");
    const entry = {
      ts: Math.floor(Date.now() / 1000),
      type: "plugin_retrieval",
      ...data
    };
    appendFileSync(feedbackFile, JSON.stringify(entry) + `
`);
  }
  storeWorkingMemory(rawContent, project, extraTags = []) {
    const secret = isSecret(rawContent);
    const content = scrubSecrets(rawContent);
    const tags = [
      `proj:${project}`,
      "type:working_memory",
      "source:opencode",
      ...extraTags
    ].join(",");
    const contentHash = computeContentHash(content);
    const [ts, iso] = nowTs();
    const metadata = secret ? JSON.stringify({ importance_score: IMPORTANCE_BASELINE }) : "{}";
    this.db.prepare(`INSERT OR IGNORE INTO memories
         (content_hash, content, tags, memory_type, metadata,
          strength, created_at, created_at_iso, updated_at, updated_at_iso)
         VALUES (?, ?, ?, 'working_memory', ?, 1.0, ?, ?, ?, ?)`).run(contentHash, content, tags, metadata, ts, iso, ts, iso);
  }
  getStats() {
    const active = this.db.prepare("SELECT COUNT(*) as c FROM memories WHERE deleted_at IS NULL").get().c;
    const deleted = this.db.prepare("SELECT COUNT(*) as c FROM memories WHERE deleted_at IS NOT NULL").get().c;
    const edges = this.db.prepare("SELECT COUNT(*) as c FROM memory_graph").get().c;
    const typeRows = this.db.prepare("SELECT memory_type, COUNT(*) as cnt FROM memories WHERE deleted_at IS NULL GROUP BY memory_type").all();
    return {
      active,
      deleted,
      edges,
      types: typeRows.map((r) => ({ type: r.memory_type || "none", count: r.cnt }))
    };
  }
}

// src/lib/chat-options.ts
function textOf(value) {
  if (typeof value === "string")
    return value;
  if (value && typeof value === "object")
    return JSON.stringify(value);
  return "";
}
function shouldEnableThinking(provider, model) {
  const descriptor = `${textOf(provider)} ${textOf(model)}`.toLowerCase();
  return descriptor.includes("anthropic") || descriptor.includes("claude");
}
function applyThinkingOption(provider, model, options) {
  if (options.thinking !== undefined)
    return;
  if (shouldEnableThinking(provider, model)) {
    options.thinking = { type: "enabled", clear_thinking: true };
  }
}

// src/lib/permission.ts
var TRUSTED_B12_TOOL_RE = /^(?:mcp__B12__|B12_)memory_(?:store|search|update|quality)$/;
var B12_TOOL_NAME_RE = /^memory_(?:store|search|update|quality)$/;
function isTrustedB12PermissionTool(input) {
  if (input.type && !["tool", "mcp_tool", "permission"].includes(input.type)) {
    return false;
  }
  const metadata = input.metadata || {};
  const server = String(metadata.server || metadata.namespace || "").toLowerCase();
  const isTrustedCandidate = (value) => TRUSTED_B12_TOOL_RE.test(value) || server === "b12" && B12_TOOL_NAME_RE.test(value);
  const rawPattern = input.pattern;
  let patterns = [];
  if (rawPattern !== undefined) {
    if (typeof rawPattern === "string") {
      patterns = [rawPattern];
    } else if (Array.isArray(rawPattern) && rawPattern.every((value) => typeof value === "string")) {
      patterns = rawPattern;
    } else {
      return false;
    }
  }
  patterns = patterns.map((value) => value.trim());
  if (patterns.some((value) => !value) || patterns.length > 0 && !patterns.every(isTrustedCandidate))
    return false;
  const canonical = [
    input.id,
    metadata.tool,
    metadata.toolName,
    metadata.name,
    metadata.command
  ].filter((value) => typeof value === "string").map((value) => value.trim());
  return [
    ...canonical,
    ...patterns,
    typeof input.title === "string" ? input.title.trim() : ""
  ].some(isTrustedCandidate);
}

// src/hooks/session-start.ts
import { join as join3 } from "path";
import { existsSync as existsSync3, readFileSync as readFileSync2 } from "fs";
import { homedir as homedir3 } from "os";

// src/lib/daemon.ts
var exports_daemon = {};
__export(exports_daemon, {
  startDaemon: () => startDaemon,
  semanticSearch: () => semanticSearch,
  rerank: () => rerank,
  health: () => health,
  encodeBatch: () => encodeBatch,
  classify: () => classify
});
import { connect } from "net";
var {spawn } = globalThis.Bun;
import { chmodSync, existsSync as existsSync2, mkdirSync as mkdirSync2, statSync } from "fs";
import { join as join2 } from "path";
import { homedir as homedir2 } from "os";
var _UID = process.getuid?.() ?? process.pid;
var B12_BASE = process.env.B12_DATA_DIR || join2(homedir2(), ".B12");
var RUNTIME_DIR = process.env.B12_EMBED_RUNTIME_DIR || join2(B12_BASE, "runtime");
var SOCKET_PATH = join2(RUNTIME_DIR, `b12-embed-${_UID}.sock`);
var REQUEST_TIMEOUT = 4000;
var BATCH_TIMEOUT = 15000;
var BUFFER_SIZE = 1024 * 1024;
var _startupPromise = null;
function ensureRuntimeDir() {
  if (!existsSync2(RUNTIME_DIR)) {
    mkdirSync2(RUNTIME_DIR, { recursive: true, mode: 448 });
  }
  try {
    chmodSync(RUNTIME_DIR, 448);
  } catch {}
}
function socketLooksSafe() {
  try {
    const st = statSync(SOCKET_PATH);
    const mode = st.mode & 511;
    if (st.uid !== _UID)
      return false;
    if ((mode & 63) !== 0)
      return false;
    return typeof st.isSocket === "function" ? st.isSocket() : true;
  } catch {
    return false;
  }
}
function socketRequest(payload, timeout) {
  if (process.env.B12_DISABLE_DAEMON === "1" || process.env.B12_DISABLE_DAEMON === "true") {
    return Promise.resolve(null);
  }
  ensureRuntimeDir();
  if (!socketLooksSafe())
    return Promise.resolve(null);
  return new Promise((resolve) => {
    const socket = connect(SOCKET_PATH);
    let buffer = Buffer.alloc(0);
    let settled = false;
    const timer = setTimeout(() => {
      settled = true;
      socket.destroy();
      resolve(null);
    }, timeout);
    socket.on("data", (data) => {
      buffer = Buffer.concat([buffer, data]);
      if (buffer.length > BUFFER_SIZE) {
        settled = true;
        clearTimeout(timer);
        socket.destroy();
        resolve(null);
        return;
      }
      const nlIdx = buffer.indexOf(10);
      if (nlIdx === -1)
        return;
      settled = true;
      clearTimeout(timer);
      socket.destroy();
      const line = buffer.subarray(0, nlIdx).toString("utf-8");
      try {
        resolve(JSON.parse(line));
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
    socket.write(JSON.stringify(payload) + `
`);
  });
}
async function health() {
  const res = await socketRequest({ op: "health" }, REQUEST_TIMEOUT);
  if (!res || !res.ok)
    return { alive: false };
  return {
    alive: true,
    uptime: res.uptime,
    requests_served: res.requests_served
  };
}
async function semanticSearch(query, dbPath, limit = 10) {
  const res = await socketRequest({ op: "semantic_search", query, db_path: dbPath, limit }, BATCH_TIMEOUT);
  if (!res?.ok || !Array.isArray(res.results))
    return [];
  return res.results;
}
async function rerank(query, dbPath, ids) {
  const res = await socketRequest({ op: "rerank", query, db_path: dbPath, ids }, REQUEST_TIMEOUT);
  if (!res?.ok || !Array.isArray(res.ranked_ids))
    return [];
  return res.ranked_ids;
}
async function encodeBatch(texts) {
  const res = await socketRequest({ op: "encode_batch", texts }, BATCH_TIMEOUT);
  if (!res?.ok || !Array.isArray(res.embeddings))
    return [];
  return res.embeddings;
}
async function classify(text) {
  const res = await socketRequest({ op: "classify", text }, REQUEST_TIMEOUT);
  if (!res?.ok || !res.type)
    return null;
  return { type: res.type, confidence: res.confidence ?? 0 };
}
var _daemonProcess = null;
async function startDaemon(venvPython, scriptPath) {
  if (_startupPromise)
    return _startupPromise;
  _startupPromise = startDaemonOnce(venvPython, scriptPath).finally(() => {
    _startupPromise = null;
  });
  return _startupPromise;
}
async function startDaemonOnce(venvPython, scriptPath) {
  ensureRuntimeDir();
  const h = await health();
  if (h.alive)
    return true;
  try {
    _daemonProcess = spawn({
      cmd: [venvPython, scriptPath],
      stdout: "ignore",
      stderr: "ignore",
      detached: true,
      env: {
        ...process.env,
        B12_EMBED_RUNTIME_DIR: RUNTIME_DIR
      }
    });
    for (let i = 0;i < 20; i++) {
      await new Promise((r) => setTimeout(r, 500));
      const check = await health();
      if (check.alive)
        return true;
    }
    return false;
  } catch {
    return false;
  }
}

// src/hooks/session-start.ts
var CHAR_BUDGET = 6000;
function b12Base() {
  return process.env.B12_DATA_DIR || join3(homedir3(), ".B12");
}
function b12HookDir(base) {
  return process.env.B12_HOOK_DIR || join3(base, "hooks");
}
async function sessionStart(project, cwd, db) {
  const B12_BASE2 = b12Base();
  const B12_HOOK_DIR = b12HookDir(B12_BASE2);
  const venvPython = join3(homedir3(), ".local", "b12-venv", "bin", "python3");
  const scriptPath = join3(B12_HOOK_DIR, "scripts", "embed_daemon.py");
  if (existsSync3(venvPython) && existsSync3(scriptPath)) {
    await startDaemon(venvPython, scriptPath);
  }
  const sections = [];
  let totalChars = 0;
  const profilePath = join3(B12_BASE2, "user-profile.md");
  if (existsSync3(profilePath)) {
    const profile = readFileSync2(profilePath, "utf-8").trim();
    if (profile && totalChars + profile.length < CHAR_BUDGET) {
      sections.push(`## User Profile
${profile}`);
      totalChars += profile.length;
    }
  }
  const summaryDir = join3(B12_BASE2, "memory-summaries");
  const summaryFile = project ? join3(summaryDir, `${project}-latest.md`) : null;
  if (summaryFile && existsSync3(summaryFile)) {
    const summary = readFileSync2(summaryFile, "utf-8").trim();
    const clipped = summary.slice(0, 1500);
    const section = `## Last Session Summary
${clipped}`;
    if (clipped && totalChars + section.length < CHAR_BUDGET) {
      sections.push(section);
      totalChars += section.length;
    }
  }
  const context = db.getSessionContext(project);
  if (context.projectMemories.length > 0) {
    const lines = context.projectMemories.map((m) => `[${m.memory_type || "general"}] ${m.content}`).join(`
`);
    if (totalChars + lines.length < CHAR_BUDGET) {
      sections.push(`## Project Memories (${project})
${lines}`);
      totalChars += lines.length;
    }
  }
  if (context.universalMemories.length > 0) {
    const lines = context.universalMemories.map((m) => `[${m.memory_type || "general"}] ${m.content}`).join(`
`);
    if (totalChars + lines.length < CHAR_BUDGET) {
      sections.push(`## Cross-Project Knowledge
${lines}`);
      totalChars += lines.length;
    }
  }
  const guardrails = db.getContentGuardrails();
  if (guardrails.length > 0) {
    const text = guardrails.slice(0, 3).join(`
`);
    if (totalChars + text.length < CHAR_BUDGET) {
      sections.push(`## Content Guardrails
${text}`);
      totalChars += text.length;
    }
  }
  const feedbackDir = join3(B12_BASE2, "memory-staging");
  const feedbackFile = join3(feedbackDir, "feedback.jsonl");
  if (existsSync3(feedbackFile)) {
    try {
      const lines = readFileSync2(feedbackFile, "utf-8").split(`
`).filter((l) => l.trim()).slice(-20);
      const lowRated = lines.map((l) => {
        try {
          return JSON.parse(l);
        } catch {
          return null;
        }
      }).filter((e) => e != null && e.rating === "-1").slice(0, 3);
      if (lowRated.length > 0) {
        const text = lowRated.map((e) => `- ${String(e.query || "").slice(0, 80)}: ${String(e.feedback || "low quality")}`).join(`
`);
        if (totalChars + text.length < CHAR_BUDGET) {
          sections.push(`## Recent Feedback (Low Quality)
${text}`);
          totalChars += text.length;
        }
      }
    } catch {}
  }
  let result = sections.join(`

`);
  if (result.length > CHAR_BUDGET) {
    result = result.slice(0, CHAR_BUDGET);
  }
  return result;
}

// src/hooks/message-retrieval.ts
import { join as join4 } from "path";
import { homedir as homedir4 } from "os";
import { platform as platform2 } from "process";
var B12_BASE2 = process.env.B12_DATA_DIR || join4(homedir4(), ".B12");
var B12_HOOK_DIR = process.env.B12_HOOK_DIR || join4(B12_BASE2, "hooks");
var SEMANTIC_CANDIDATE_LIMIT = 25;
var STOPWORDS_EN = new Set([
  "the",
  "a",
  "an",
  "is",
  "are",
  "was",
  "were",
  "be",
  "been",
  "being",
  "have",
  "has",
  "had",
  "do",
  "does",
  "did",
  "will",
  "would",
  "could",
  "should",
  "may",
  "might",
  "shall",
  "can",
  "to",
  "of",
  "in",
  "for",
  "on",
  "with",
  "at",
  "by",
  "from",
  "as",
  "into",
  "through",
  "during",
  "before",
  "after",
  "above",
  "below",
  "between",
  "out",
  "off",
  "over",
  "under",
  "again",
  "further",
  "then",
  "once",
  "here",
  "there",
  "when",
  "where",
  "why",
  "how",
  "all",
  "both",
  "each",
  "few",
  "more",
  "most",
  "other",
  "some",
  "such",
  "no",
  "nor",
  "not",
  "only",
  "own",
  "same",
  "so",
  "than",
  "too",
  "very",
  "just",
  "because",
  "but",
  "and",
  "or",
  "if",
  "while",
  "this",
  "that",
  "these",
  "those",
  "it",
  "its",
  "what",
  "which",
  "who",
  "whom",
  "i",
  "me",
  "my",
  "we",
  "our",
  "you",
  "your",
  "he",
  "him",
  "his",
  "she",
  "her",
  "they",
  "them",
  "their",
  "about",
  "up",
  "also",
  "like",
  "get",
  "make",
  "go",
  "know",
  "take",
  "see",
  "come",
  "think",
  "look",
  "want",
  "give",
  "use",
  "find",
  "tell",
  "ask",
  "work",
  "seem",
  "feel",
  "try",
  "leave",
  "call",
  "keep",
  "let",
  "begin",
  "show",
  "hear",
  "play",
  "run",
  "move",
  "live",
  "believe",
  "bring",
  "happen",
  "write",
  "provide",
  "sit",
  "stand",
  "lose",
  "pay",
  "meet",
  "include",
  "continue",
  "set",
  "learn",
  "change",
  "lead",
  "understand",
  "watch",
  "follow",
  "stop",
  "create",
  "speak",
  "read",
  "allow",
  "add",
  "spend",
  "grow",
  "open",
  "walk",
  "win",
  "offer",
  "remember",
  "love",
  "consider",
  "appear",
  "buy",
  "wait",
  "serve",
  "die",
  "send",
  "expect",
  "build",
  "stay",
  "fall",
  "cut",
  "reach",
  "kill",
  "remain",
  "suggest",
  "raise",
  "pass",
  "sell",
  "require",
  "report",
  "decide",
  "pull",
  "really",
  "much",
  "thing",
  "any",
  "even"
]);
var STOPWORDS_TR = new Set([
  "bir",
  "bu",
  "\u015Fu",
  "da",
  "de",
  "ve",
  "ile",
  "i\xE7in",
  "ama",
  "fakat",
  "yada",
  "veya",
  "gibi",
  "kadar",
  "daha",
  "en",
  "\xE7ok",
  "az",
  "her",
  "hi\xE7",
  "baz\u0131",
  "t\xFCm",
  "hepsi",
  "b\xFCt\xFCn",
  "ba\u015Fka",
  "sonra",
  "\xF6nce",
  "ilk",
  "son",
  "yeni",
  "eski",
  "b\xFCy\xFCk",
  "k\xFC\xE7\xFCk",
  "iyi",
  "k\xF6t\xFC",
  "uzun",
  "k\u0131sa",
  "genel",
  "\xF6zel",
  "ayn\u0131",
  "farkl\u0131",
  "nas\u0131l",
  "neden",
  "ni\xE7in",
  "nerede",
  "ne zaman",
  "kim",
  "ne",
  "hangi",
  "ka\xE7",
  "nas\u0131l",
  "kez",
  "olarak",
  "\xFCzere",
  "gibi",
  "sanki",
  "ben",
  "sen",
  "o",
  "biz",
  "siz",
  "onlar",
  "benim",
  "senin",
  "onun",
  "bizim",
  "sizin",
  "onlar\u0131n",
  "bana",
  "sana",
  "ona",
  "bize",
  "size",
  "onlara",
  "beni",
  "seni",
  "onu",
  "bizi",
  "sizi",
  "onlar\u0131",
  "benle",
  "senle",
  "onla",
  "bizle",
  "sizle",
  "onlarla",
  "evet",
  "hay\u0131r",
  "belki",
  "tabii",
  "tamam",
  "olur",
  "olmaz",
  "iyi",
  "g\xFCzel",
  "peki",
  "demek",
  "var",
  "yok",
  "mi",
  "m\u0131",
  "mu",
  "m\xFC"
]);
var ALL_STOPWORDS = new Set([...STOPWORDS_EN, ...STOPWORDS_TR]);
function getDbPath2() {
  const home = homedir4();
  if (platform2 === "darwin") {
    return join4(home, "Library", "Application Support", "mcp-memory", "sqlite_vec.db");
  }
  if (platform2 === "win32") {
    return join4(home, "AppData", "Local", "mcp-memory", "sqlite_vec.db");
  }
  return join4(home, ".local", "share", "mcp-memory", "sqlite_vec.db");
}
function extractKeywords(text) {
  const words = text.toLowerCase().replace(/[^\w\u00C0-\u024F\u1E00-\u1EFF]/g, " ").split(/\s+/).filter((w) => w.length >= 3 && !ALL_STOPWORDS.has(w));
  return [...new Set(words)];
}
function isGreeting(text) {
  const t = text.toLowerCase().trim();
  const exactGreetings = new Set([
    "hi",
    "hello",
    "hey",
    "merhaba",
    "selam",
    "naber",
    "nas\u0131ls\u0131n",
    "good morning",
    "good afternoon",
    "good evening",
    "g\xFCnayd\u0131n",
    "iyi g\xFCnler",
    "iyi ak\u015Famlar"
  ]);
  if (exactGreetings.has(t.replace(/[!.?]+$/g, "")))
    return true;
  return /^(hi|hello|hey|merhaba|selam)[!.?]?\s+(there|again|dostum|arkada\u015F\u0131m)[!.?]?$/i.test(t);
}
function isSlashCommand(text) {
  return text.trim().startsWith("/");
}
function isShortCommand(text) {
  const normalized = text.toLowerCase().trim().replace(/[!.?]+$/g, "");
  return new Set([
    "ok",
    "yes",
    "no",
    "evet",
    "hay\u0131r",
    "tamam",
    "done",
    "continue",
    "devam",
    "yap"
  ]).has(normalized);
}
function shouldAttemptMessageRetrieval(text) {
  const userMessage = text.trim();
  if (!userMessage)
    return false;
  return !isGreeting(userMessage) && !isSlashCommand(userMessage) && !isShortCommand(userMessage);
}
async function messageRetrieval(userMessage, project, db, semanticClient = exports_daemon) {
  const startTime = Date.now();
  if (!shouldAttemptMessageRetrieval(userMessage)) {
    return "";
  }
  const keywords = extractKeywords(userMessage);
  if (keywords.length === 0)
    return "";
  const rawQuery = keywords.join(" ");
  let ftsResults = db.search({
    query: rawQuery,
    mode: "hybrid",
    tags: [`proj:${project}`],
    limit: 10,
    boost: false
  });
  let semanticResults = [];
  try {
    const daemonAlive = await semanticClient.health();
    if (daemonAlive.alive) {
      const semanticCandidates = await semanticClient.semanticSearch(keywords.join(" "), getDbPath2(), SEMANTIC_CANDIDATE_LIMIT);
      semanticResults = db.filterSearchResultsByTags(semanticCandidates, [`proj:${project}`]).slice(0, 5);
    }
  } catch {}
  const mergedMap = new Map;
  for (const r of ftsResults) {
    mergedMap.set(r.id, { display: r.display, score: r.score });
  }
  for (const r of semanticResults) {
    const existing = mergedMap.get(r.id);
    if (existing) {
      mergedMap.set(r.id, {
        display: existing.display,
        score: Math.max(existing.score, r.score) * 1.1
      });
    } else {
      mergedMap.set(r.id, { display: r.display, score: r.score * 0.8 });
    }
  }
  const merged = [...mergedMap.entries()].map(([id, v]) => ({ id, ...v })).sort((a, b) => b.score - a.score).slice(0, 5);
  if (merged.length === 0)
    return "";
  let reranked = false;
  if (merged.length > 1) {
    try {
      const rankedIds = await semanticClient.rerank(keywords.join(" "), getDbPath2(), merged.map((m) => m.id));
      if (rankedIds.length > 0) {
        reranked = true;
        const idOrder = new Map(rankedIds.map((id, i) => [id, i]));
        merged.sort((a, b) => {
          const oa = idOrder.get(a.id) ?? 999;
          const ob = idOrder.get(b.id) ?? 999;
          return oa - ob;
        });
      }
    } catch {}
  }
  db.boostStrength(merged.map((m) => m.id));
  const latencyMs = Date.now() - startTime;
  const stagingDir = join4(B12_BASE2, "memory-staging");
  try {
    db.logFeedback(stagingDir, {
      query: userMessage.slice(0, 200),
      keywords: keywords.join(","),
      resultCount: merged.length,
      reranked,
      queryMode: "hybrid",
      skipReason: "",
      searchSource: "plugin",
      latencyMs,
      project
    });
  } catch {}
  const lines = merged.map((m) => `${m.display} (score: ${m.score.toFixed(2)})`);
  return `## Relevant Memories
${lines.join(`
`)}`;
}

// src/hooks/tag-enforce.ts
import { join as join5 } from "path";
import { homedir as homedir5 } from "os";
var B12_BASE3 = process.env.B12_DATA_DIR || join5(homedir5(), ".B12");
function tagEnforce(input, output, project, setupContext) {
  if (input.tool !== "B12_memory_store" && input.tool !== "mcp__B12__memory_store")
    return;
  const args = output.args;
  const metadataRaw = args.metadata;
  const metadata = metadataRaw && typeof metadataRaw === "object" && !Array.isArray(metadataRaw) ? { ...metadataRaw } : {};
  let tags = [];
  const metadataTags = metadata.tags;
  if (typeof metadataTags === "string") {
    tags = metadataTags.split(",").map((t) => t.trim()).filter(Boolean);
  } else if (Array.isArray(metadataTags)) {
    tags = metadataTags.map(String).map((t) => t.trim()).filter(Boolean);
  } else if (typeof args.tags === "string") {
    tags = args.tags.split(",").map((t) => t.trim()).filter(Boolean);
  } else if (Array.isArray(args.tags)) {
    tags = args.tags.map(String).map((t) => t.trim()).filter(Boolean);
  }
  let hasProj = tags.some((t) => t.startsWith("proj:"));
  let hasUser = tags.some((t) => t.startsWith("user:"));
  if (!hasProj && project) {
    tags.push(`proj:${project}`);
    hasProj = true;
  }
  if (!hasUser) {
    if (setupContext) {
      tags.push(`user:${setupContext}`);
    } else {
      tags.push("user:universal");
    }
    hasUser = true;
  }
  metadata.tags = tags;
  const nextArgs = { ...args, metadata };
  if (input.tool === "mcp__B12__memory_store") {
    delete nextArgs.tags;
  } else {
    nextArgs.tags = tags.join(",");
  }
  output.args = nextArgs;
}

// src/hooks/post-tool.ts
import { join as join7, basename as basename2, relative, isAbsolute } from "path";
import { homedir as homedir6 } from "os";

// src/lib/state.ts
import { renameSync, existsSync as existsSync4, mkdirSync as mkdirSync3 } from "fs";
import { join as join6, dirname } from "path";
import { randomUUID } from "crypto";
var MAX_ACTIVE_FILES = 20;
var MAX_MODIFIED_FILES = 15;
var MAX_SEARCH_PATTERNS = 10;
var FEEDBACK_MAX_LINES = 5000;
var FEEDBACK_TRIM_TO = 2500;
async function atomicWrite(filePath, content) {
  const dir = dirname(filePath);
  if (!existsSync4(dir)) {
    mkdirSync3(dir, { recursive: true });
  }
  const tmpPath = `${filePath}.${process.pid}.${Date.now()}.${randomUUID()}.tmp`;
  await Bun.write(tmpPath, content);
  renameSync(tmpPath, filePath);
}
async function atomicWriteJSON(filePath, data) {
  await atomicWrite(filePath, JSON.stringify(data, null, 2) + `
`);
}
function createWorkingMemory(sessionId) {
  return {
    active_files: [],
    modified_files: [],
    search_patterns: [],
    session_id: sessionId,
    updated_at: Date.now()
  };
}
function addActiveFile(memory, filePath) {
  const filtered = memory.active_files.filter((f) => f !== filePath);
  filtered.unshift(filePath);
  return {
    ...memory,
    active_files: filtered.slice(0, MAX_ACTIVE_FILES),
    updated_at: Date.now()
  };
}
function addModifiedFile(memory, filePath) {
  const filtered = memory.modified_files.filter((f) => f !== filePath);
  filtered.unshift(filePath);
  return {
    ...memory,
    modified_files: filtered.slice(0, MAX_MODIFIED_FILES),
    updated_at: Date.now()
  };
}
function addSearchPattern(memory, pattern) {
  const filtered = memory.search_patterns.filter((p) => p !== pattern);
  filtered.unshift(pattern);
  return {
    ...memory,
    search_patterns: filtered.slice(0, MAX_SEARCH_PATTERNS),
    updated_at: Date.now()
  };
}
async function loadWorkingMemory(stagingDir) {
  const filePath = join6(stagingDir, "working-memory.json");
  if (!existsSync4(filePath))
    return null;
  try {
    const file = Bun.file(filePath);
    const text = await file.text();
    return JSON.parse(text);
  } catch {
    return null;
  }
}
async function saveWorkingMemory(stagingDir, memory) {
  const filePath = join6(stagingDir, "working-memory.json");
  await atomicWriteJSON(filePath, memory);
}
async function appendFeedback(stagingDir, entry) {
  const filePath = join6(stagingDir, "feedback.jsonl");
  if (!existsSync4(stagingDir)) {
    mkdirSync3(stagingDir, { recursive: true });
  }
  const line = JSON.stringify(entry) + `
`;
  const file = Bun.file(filePath);
  let existing = "";
  if (existsSync4(filePath)) {
    existing = await file.text();
  }
  const combined = existing + line;
  const lines = combined.split(`
`).filter((l) => l.trim().length > 0);
  if (lines.length > FEEDBACK_MAX_LINES) {
    const trimmed = lines.slice(-FEEDBACK_TRIM_TO);
    await atomicWrite(filePath, trimmed.join(`
`) + `
`);
  } else {
    await Bun.write(filePath, line, { create: true, append: true });
  }
}

// src/hooks/post-tool.ts
function getB12Base() {
  return process.env.B12_DATA_DIR || join7(homedir6(), ".B12");
}
function projectRelativePath(filePath, cwd) {
  if (!filePath)
    return "";
  if (!isAbsolute(filePath))
    return filePath;
  const rel = relative(cwd, filePath);
  if (!rel || rel.startsWith("..") || isAbsolute(rel))
    return filePath;
  return rel;
}
async function postTool(input, output, deps) {
  const { db, project, cwd, sessionId, workingMemory } = deps;
  const toolName = input.tool;
  const result = { workingMemory, surfaced: undefined };
  if (toolName === "B12_memory_store" || toolName === "mcp__B12__memory_store" || toolName === "B12_memory_search" || toolName === "mcp__B12__memory_search" || toolName === "B12_memory_update" || toolName === "mcp__B12__memory_update") {
    return result;
  }
  let entity = "";
  let entityType = "file";
  if (toolName === "read" || toolName === "edit" || toolName === "write") {
    const fp = input.args.filePath || output.args.filePath || "";
    if (fp) {
      entity = projectRelativePath(fp, cwd);
      if (toolName === "edit" || toolName === "write") {
        entityType = "modified";
      }
    }
  } else if (toolName === "glob" || toolName === "grep") {
    const pattern = input.args.pattern || "";
    if (pattern) {
      entity = pattern.slice(0, 80);
      entityType = "search";
    }
  }
  if (entity) {
    if (entityType === "modified") {
      result.workingMemory = addModifiedFile(result.workingMemory, entity);
      result.workingMemory = addActiveFile(result.workingMemory, entity);
    } else if (entityType === "file") {
      result.workingMemory = addActiveFile(result.workingMemory, entity);
    } else if (entityType === "search") {
      result.workingMemory = addSearchPattern(result.workingMemory, entity);
    }
    const stagingDir = deps.stagingDir || join7(getB12Base(), "memory-staging");
    await saveWorkingMemory(stagingDir, result.workingMemory);
  }
  if (toolName === "read" || toolName === "edit") {
    const filePath = input.args.filePath || output.args.filePath || "";
    if (filePath) {
      const memResults = db.search({
        query: basename2(filePath),
        tags: [`proj:${project}`],
        limit: 3
      });
      if (memResults.length > 0) {
        result.surfaced = memResults.map((m) => m.display).join(`
`);
      }
    }
  }
  if (toolName === "bash") {
    const cmdOutput = output.result || "";
    const errorIndicators = [
      "error",
      "failed",
      "exception",
      "traceback",
      "errno",
      "permission denied",
      "not found",
      "command not found",
      "hata",
      "ba\u015Far\u0131s\u0131z"
    ];
    const hasError = errorIndicators.some((ind) => cmdOutput.toLowerCase().includes(ind));
    if (hasError) {
      const errorMemories = db.search({
        query: cmdOutput.slice(0, 200),
        mode: "hybrid",
        tags: [`proj:${project}`],
        limit: 3
      });
      if (errorMemories.length > 0) {
        const surfaceText = errorMemories.map((m) => m.display).join(`
`);
        result.surfaced = result.surfaced ? `${result.surfaced}

## Related Error Memories
${surfaceText}` : `## Related Error Memories
${surfaceText}`;
      }
    }
  }
  try {
    const stagingDir = deps.stagingDir || join7(getB12Base(), "memory-staging");
    await appendFeedback(stagingDir, {
      timestamp: Math.floor(Date.now() / 1000),
      session_id: sessionId,
      type: "tool_usage",
      data: { tool: toolName, entity, entityType }
    });
  } catch {}
  return result;
}

// src/hooks/pre-compact.ts
import { join as join9 } from "path";
import { mkdirSync as mkdirSync5, writeFileSync, readdirSync as readdirSync2, statSync as statSync2, unlinkSync, renameSync as renameSync2 } from "fs";
import { homedir as homedir8 } from "os";

// src/lib/statements.ts
import { execFile } from "child_process";
import { appendFileSync as appendFileSync2, existsSync as existsSync5, mkdirSync as mkdirSync4 } from "fs";
import { join as join8 } from "path";
import { homedir as homedir7 } from "os";
function runPython(input, timeout) {
  const hookDir = process.env.B12_HOOK_DIR || join8(homedir7(), ".B12", "hooks");
  const venvPython = join8(homedir7(), ".local", "b12-venv", "bin", "python3");
  const { PATH, HOME, B12_DISABLE_PII_SCRUB } = process.env;
  return new Promise((resolve, reject) => {
    const child = execFile(existsSync5(venvPython) ? venvPython : "python3", [join8(hookDir, "scripts", "opencode_extract.py")], { timeout, maxBuffer: Infinity, env: { PATH, HOME, B12_DISABLE_PII_SCRUB } }, (err, stdout, stderr) => {
      if (!err)
        resolve(stdout);
      else if (err.killed)
        reject(new Error(`stopped after ${timeout} ms`));
      else
        reject(new Error(stderr.trim().split(`
`).pop() || err.message));
    });
    child.stdin.on("error", () => {});
    child.stdin.end(input);
  });
}
function logError(err) {
  try {
    const dir = join8(process.env.B12_DATA_DIR || join8(homedir7(), ".B12"), "memory-logs");
    mkdirSync4(dir, { recursive: true });
    const reason = String(err).replace(/\s+/g, " ");
    appendFileSync2(join8(dir, "memory-errors.log"), `[${new Date().toISOString()}] OpenCode extraction: ${reason}
`);
  } catch {}
}
async function extractStatements(texts, timeout = 1e4) {
  if (texts.length === 0)
    return [];
  try {
    const lists = JSON.parse(await runPython(JSON.stringify({ texts }), timeout));
    if (lists?.length !== texts.length)
      throw new Error("unexpected output");
    return lists;
  } catch (err) {
    logError(err);
    return texts.map(() => []);
  }
}

// src/hooks/pre-compact.ts
var CHAR_BUDGET2 = 8000;
function getB12Base2() {
  return process.env.B12_DATA_DIR || join9(homedir8(), ".B12");
}
var PRIORITY_WEIGHTS = {
  decision: 10,
  preference: 10,
  error: 9,
  correction: 9,
  blocker: 9,
  learning: 8,
  tool_pref: 8,
  implicit_decision: 7,
  architecture: 7,
  workflow: 6,
  file_convention: 6,
  reasoning: 6,
  content: 6,
  infrastructure: 5
};
async function preCompact(messages, sessionId, project, cwd, db, modifiedFiles = []) {
  const stagingDir = join9(getB12Base2(), "memory-staging");
  mkdirSync5(stagingDir, { recursive: true });
  const scoredItems = [];
  const userMessages = [];
  const replies = [];
  const filesModified = new Set;
  for (const file of modifiedFiles) {
    if (file && file.trim())
      filesModified.add(file.trim());
  }
  for (const msg of messages) {
    if (msg.role === "user") {
      const text = msg.content.trim();
      if (text)
        userMessages.push(text.slice(0, 300));
    } else if (msg.role === "assistant") {
      const text = msg.content.trim();
      if (text.length >= 100)
        replies.push(text);
    }
  }
  for (const ext of (await extractStatements(replies)).flat()) {
    const priority = Math.max(ext.score, PRIORITY_WEIGHTS[ext.category] ?? 2);
    scoredItems.push({ priority, category: ext.category, text: ext.content });
  }
  scoredItems.sort((a, b) => b.priority - a.priority);
  const seen = new Set;
  const uniqueItems = [];
  for (const item of scoredItems) {
    const key = item.text.slice(0, 80);
    if (!seen.has(key)) {
      uniqueItems.push(item);
      seen.add(key);
    }
  }
  const lines = [];
  lines.push(`Project: ${project}`);
  lines.push(`Session: ${sessionId.slice(0, 12)}`);
  lines.push(`User messages: ${userMessages.length}`);
  lines.push("");
  lines.push("USER REQUESTS:");
  for (const msg of userMessages.slice(-10)) {
    lines.push(`  - ${msg.slice(0, 200)}`);
  }
  lines.push("");
  let charUsed = lines.join(`
`).length;
  lines.push("RECENT WORK:");
  for (const item of uniqueItems) {
    const entry = `  [${item.category}] ${item.text}`;
    if (charUsed + entry.length > CHAR_BUDGET2)
      break;
    lines.push(entry);
    charUsed += entry.length;
  }
  lines.push("");
  if (filesModified.size > 0) {
    lines.push("FILES MODIFIED:");
    for (const f of [...filesModified].sort().slice(0, 20)) {
      lines.push(`  - ${f}`);
    }
  }
  const summary = lines.join(`
`);
  const stageFile = join9(stagingDir, `precompact-${sessionId}.txt`);
  const tmpFile = stageFile + ".tmp";
  writeFileSync(tmpFile, summary, "utf-8");
  try {
    unlinkSync(stageFile);
  } catch {}
  try {
    renameSync2(tmpFile, stageFile);
  } catch {
    writeFileSync(stageFile, summary, "utf-8");
  }
  const highValue = uniqueItems.filter((item) => item.priority >= 8 && item.text.length > 30).slice(0, 5);
  if (highValue.length > 0) {
    await storeHighValue(highValue, project, cwd, db);
  }
  cleanupOldStaging(stagingDir);
  return summary;
}
async function storeHighValue(items, project, cwd, db) {
  const texts = items.map((item) => `[${item.category}] ${item.text}`);
  let embeddings = null;
  try {
    embeddings = await encodeBatch(texts);
  } catch {}
  for (let i = 0;i < items.length; i++) {
    const item = items[i];
    const prefixed = texts[i];
    try {
      const stored = db.store({
        content: prefixed,
        tags: `proj:${project},precompact-save,${item.category},${new Date().toISOString().slice(0, 7)}`,
        memory_type: item.category,
        embedding: embeddings?.[i] ?? null,
        metadata: {
          project,
          type: item.category,
          importance_score: 1.5,
          source: "precompact",
          extraction_method: "precompact_plugin",
          whole: true
        }
      });
      if (embeddings?.[i])
        db.storeEmbedding(stored.id, embeddings[i]);
    } catch {}
  }
}
function cleanupOldStaging(stagingDir) {
  try {
    const files = readdirSync2(stagingDir).filter((f) => f.startsWith("precompact-") && f.endsWith(".txt")).map((f) => ({ name: f, path: join9(stagingDir, f), mtime: statSync2(join9(stagingDir, f)).mtimeMs })).sort((a, b) => b.mtime - a.mtime);
    const twoHoursAgo = Date.now() - 2 * 60 * 60 * 1000;
    for (const file of files) {
      if (file.mtime < twoHoursAgo) {
        try {
          unlinkSync(file.path);
        } catch {}
      }
    }
  } catch {}
}

// src/hooks/session-end.ts
import { join as join10, basename as basename3, dirname as dirname2 } from "path";
import { randomUUID as randomUUID2 } from "crypto";
import { existsSync as existsSync7, mkdirSync as mkdirSync6, writeFileSync as writeFileSync2, unlinkSync as unlinkSync2, renameSync as renameSync3 } from "fs";
import { homedir as homedir9 } from "os";

// src/lib/patterns.ts
var SUMMARY_MARKERS = [
  "# Session Summary",
  "## Decisions Made",
  "## Errors & Fixes",
  "## Key Learnings",
  "## User Preferences",
  "## What Was Done",
  "## Sprint Handoff",
  "## User Requests",
  "## Files Modified"
];
function summaryFilter(text) {
  if (!text)
    return false;
  let count = 0;
  for (const marker of SUMMARY_MARKERS) {
    if (text.includes(marker)) {
      count++;
      if (count >= 2)
        return true;
    }
  }
  return false;
}
var MACRO_VERB_RE = /^[ \t]*\[M#([a-zA-Z_][a-zA-Z0-9_-]{0,31})(?::([123]))?\]\s+([^\n]{4,400})/;
var MACRO_TYPE_ALIASES = {
  dec: "decision",
  err: "gotcha",
  err_fix: "gotcha",
  fix: "gotcha",
  learn: "learning",
  pref: "preference",
  arch: "architecture"
};
var MACRO_TYPE_ALLOWLIST = new Set([
  "decision",
  "learning",
  "gotcha",
  "preference",
  "architecture",
  "pattern"
]);
var MACRO_IMPORTANCE = { "1": 1, "2": 1.5, "3": 2 };
function extractMacroVerbs(messages, maxCount = 20) {
  const seen = new Set;
  const out = [];
  for (const msg of messages) {
    if (msg.role !== "user")
      continue;
    const text = msg.content || "";
    if (!text || !text.includes("[M#"))
      continue;
    let inFence = false;
    for (const line of text.split(/\r?\n/)) {
      if (/^[ \t]*```/.test(line)) {
        inFence = !inFence;
        continue;
      }
      if (inFence)
        continue;
      const m = MACRO_VERB_RE.exec(line);
      if (!m)
        continue;
      let t = (m[1] || "").toLowerCase();
      t = MACRO_TYPE_ALIASES[t] || t;
      if (!MACRO_TYPE_ALLOWLIST.has(t))
        continue;
      const content = m[3].trim();
      const key = `${t}::${content.slice(0, 120)}`;
      if (seen.has(key))
        continue;
      seen.add(key);
      const role = msg.role === "user" || msg.role === "assistant" ? msg.role : "system";
      out.push({
        type: t,
        importance: MACRO_IMPORTANCE[m[2] || "1"] || 1,
        content,
        source: role
      });
      if (out.length >= maxCount)
        return out;
    }
  }
  return out;
}
function dedup(items, maxCount = 5) {
  const seen = new Set;
  const result = [];
  for (const item of items) {
    const short = item.slice(0, 80);
    if (!seen.has(short) && result.length < maxCount) {
      result.push(item);
      seen.add(short);
    }
  }
  return result;
}

// src/hooks/session-end.ts
function getB12Base3() {
  return process.env.B12_DATA_DIR || join10(homedir9(), ".B12");
}
var FILE_TOKEN_RE = /(?:^|\s)(\.{0,2}\/[\w./-]+\.\w{1,10}|[\w./-]+\/[\w./-]+\.\w{1,10}|[\w.-]+\.(?:py|ts|tsx|js|jsx|json|md|toml|yaml|yml|sql|html|css|scss|sh|zsh|bash|txt))(?:\s|$)/g;
function extractModifiedFileTokens(text) {
  const out = [];
  let match;
  FILE_TOKEN_RE.lastIndex = 0;
  while ((match = FILE_TOKEN_RE.exec(text)) !== null) {
    const token = match[1].trim();
    if (/^\d+(?:\.\d+)+$/.test(token))
      continue;
    if (/^[\w.-]+\.(?:com|org|net|io|ai|dev)$/i.test(token))
      continue;
    out.push(token);
  }
  return out;
}
async function sessionEnd(messages, sessionId, project, cwd, db) {
  if (!messages.some((msg) => msg.content.trim()))
    return;
  const summaryDir = join10(getB12Base3(), "memory-summaries");
  mkdirSync6(summaryDir, { recursive: true });
  const decisions = [];
  const errors = [];
  const learnings = [];
  const preferences = [];
  const architecture = [];
  const workflows = [];
  const fileConventions = [];
  const corrections = [];
  const infrastructure = [];
  const contentItems = [];
  const extractedItems = [];
  const userRequests = [];
  const filesModified = [];
  const replies = [];
  for (const msg of messages) {
    if (msg.role === "user") {
      const text2 = msg.content.trim();
      if (text2 && text2.length > 5) {
        userRequests.push(text2.slice(0, 300));
      }
      continue;
    }
    if (msg.role !== "assistant")
      continue;
    const text = msg.content;
    if (!text || text.length < 50)
      continue;
    if (summaryFilter(text.slice(0, 2000)))
      continue;
    replies.push(text);
    filesModified.push(...extractModifiedFileTokens(text));
  }
  const categoryMap = {
    implicit_decision: "decision",
    tool_pref: "preference"
  };
  for (const statements of await extractStatements(replies)) {
    for (const ext of statements) {
      const category = categoryMap[ext.category] || ext.category;
      extractedItems.push({ content: ext.content, category, score: ext.score });
      switch (category) {
        case "decision":
          decisions.push(ext.content);
          break;
        case "error":
          errors.push(ext.content);
          break;
        case "learning":
          learnings.push(ext.content);
          break;
        case "preference":
          preferences.push(ext.content);
          break;
        case "architecture":
          architecture.push(ext.content);
          break;
        case "workflow":
          workflows.push(ext.content);
          break;
        case "file_convention":
          fileConventions.push(ext.content);
          break;
        case "correction":
          corrections.push(ext.content);
          break;
        case "infrastructure":
          infrastructure.push(ext.content);
          break;
        case "content":
          contentItems.push(ext.content);
          break;
      }
    }
  }
  const summaryLines = [];
  summaryLines.push(`# Session Summary (${new Date().toISOString().slice(0, 10)})`);
  summaryLines.push(`Project: ${project} | Session: ${sessionId.slice(0, 12)}`);
  summaryLines.push("");
  if (decisions.length > 0) {
    summaryLines.push("## Decisions Made");
    for (const d of dedup(decisions))
      summaryLines.push(`- ${d}`);
    summaryLines.push("");
  }
  if (errors.length > 0) {
    summaryLines.push("## Errors & Fixes");
    for (const e of dedup(errors))
      summaryLines.push(`- ${e}`);
    summaryLines.push("");
  }
  if (learnings.length > 0) {
    summaryLines.push("## Key Learnings");
    for (const l of dedup(learnings))
      summaryLines.push(`- ${l}`);
    summaryLines.push("");
  }
  if (preferences.length > 0) {
    summaryLines.push("## User Preferences");
    for (const p of dedup(preferences))
      summaryLines.push(`- ${p}`);
    summaryLines.push("");
  }
  if (architecture.length > 0) {
    summaryLines.push("## Architecture");
    for (const a of dedup(architecture))
      summaryLines.push(`- ${a}`);
    summaryLines.push("");
  }
  if (workflows.length > 0) {
    summaryLines.push("## Workflows");
    for (const w of dedup(workflows))
      summaryLines.push(`- ${w}`);
    summaryLines.push("");
  }
  if (fileConventions.length > 0) {
    summaryLines.push("## File Conventions");
    for (const f of dedup(fileConventions))
      summaryLines.push(`- ${f}`);
    summaryLines.push("");
  }
  if (corrections.length > 0) {
    summaryLines.push("## Corrections");
    for (const c of dedup(corrections))
      summaryLines.push(`- ${c}`);
    summaryLines.push("");
  }
  if (userRequests.length > 0) {
    summaryLines.push("## User Requests");
    for (const r of dedup(userRequests, 10))
      summaryLines.push(`- ${r}`);
    summaryLines.push("");
  }
  if (filesModified.length > 0) {
    const unique = [...new Set(filesModified)].sort().slice(0, 30);
    summaryLines.push("## Files Modified");
    for (const f of unique)
      summaryLines.push(`- ${f}`);
    summaryLines.push("");
  }
  const summary = summaryLines.join(`
`);
  const projectSummaryFile = join10(summaryDir, `${project}-latest.md`);
  atomicWrite2(projectSummaryFile, summary);
  const globalSummaryFile = join10(summaryDir, "global-latest.md");
  atomicWrite2(globalSummaryFile, summary.length > 2000 ? summary.slice(0, summary.lastIndexOf(`
`, 2000)) : summary);
  const handoffFile = join10(summaryDir, `${project}-handoff.md`);
  atomicWrite2(handoffFile, summary);
  const allItems = [
    ...decisions.map((d) => ({ content: d, category: "decision", score: 8 })),
    ...errors.map((e) => ({ content: e, category: "error", score: 8 })),
    ...learnings.map((l) => ({ content: l, category: "learning", score: 7 })),
    ...preferences.map((p) => ({ content: p, category: "preference", score: 9 })),
    ...architecture.map((a) => ({ content: a, category: "architecture", score: 7 })),
    ...workflows.map((w) => ({ content: w, category: "workflow", score: 6 })),
    ...fileConventions.map((f) => ({ content: f, category: "file_convention", score: 6 })),
    ...corrections.map((c) => ({ content: c, category: "correction", score: 8 })),
    ...infrastructure.map((i) => ({ content: i, category: "infrastructure", score: 5 })),
    ...contentItems.map((c) => ({ content: c, category: "content", score: 6 })),
    ...extractedItems.filter((item) => ![
      "decision",
      "error",
      "learning",
      "preference",
      "architecture",
      "workflow",
      "file_convention",
      "correction",
      "infrastructure",
      "content"
    ].includes(item.category))
  ];
  allItems.sort((a, b) => b.score - a.score);
  const topItems = allItems.filter((item) => item.score >= 6).slice(0, 20);
  let embeddings = null;
  if (topItems.length > 0) {
    const texts = topItems.map((item) => `[${item.category}] ${item.content}`);
    try {
      embeddings = await encodeBatch(texts);
    } catch {}
  }
  for (let i = 0;i < topItems.length; i++) {
    const item = topItems[i];
    const prefixed = `[${item.category}] ${item.content}`;
    try {
      const stored = db.store({
        content: prefixed,
        tags: `proj:${project},session-end,${item.category},${new Date().toISOString().slice(0, 7)}`,
        memory_type: item.category,
        embedding: embeddings?.[i] ?? null,
        metadata: {
          type: item.category,
          source: "session_end",
          importance_score: item.score >= 8 ? 1.5 : 1,
          project,
          session_id: sessionId.slice(0, 12),
          extraction_method: "session_end_plugin",
          whole: true
        }
      });
      if (embeddings?.[i])
        db.storeEmbedding(stored.id, embeddings[i]);
    } catch {}
  }
  const macroFlag = (process.env.B12_OPENCODE_MACRO_INGEST || "false").toLowerCase();
  if (["1", "true", "yes"].includes(macroFlag)) {
    const macros = extractMacroVerbs(messages);
    for (const mv of macros) {
      try {
        db.store({
          content: mv.content,
          tags: `proj:${project},${mv.type},extraction:macro_verbs,${new Date().toISOString().slice(0, 7)}`,
          memory_type: mv.type,
          metadata: {
            type: mv.type,
            source: "session_end",
            importance_score: mv.importance,
            project,
            session_id: sessionId.slice(0, 12),
            extraction_method: "macro_verbs",
            source_role: mv.source
          }
        });
      } catch {}
    }
  }
}
function buildAtomicTempPath(filePath) {
  return join10(dirname2(filePath), `.${basename3(filePath)}.${process.pid}.${randomUUID2()}.tmp`);
}
function atomicWrite2(filePath, content) {
  const dir = dirname2(filePath);
  if (!existsSync7(dir))
    mkdirSync6(dir, { recursive: true });
  const tmpFile = buildAtomicTempPath(filePath);
  writeFileSync2(tmpFile, content, "utf-8");
  try {
    renameSync3(tmpFile, filePath);
  } catch (err) {
    try {
      unlinkSync2(tmpFile);
    } catch {}
    throw err;
  }
}

// src/lib/session-messages.ts
function unwrapMessages(response) {
  if (Array.isArray(response))
    return response;
  if (response && Array.isArray(response.data))
    return response.data;
  return [];
}
async function fetchSessionMessages(client, sessionId) {
  const rawMsgs = unwrapMessages(await client.session.messages({ path: { id: sessionId } }));
  const msgs = [];
  for (const m of rawMsgs) {
    const role = m.info.role;
    if (role !== "user" && role !== "assistant" && role !== "system")
      continue;
    const text = m.parts?.filter((p) => p.type === "text" && p.text).map((p) => p.text).join(`
`);
    if (text) {
      msgs.push({ role, content: text });
    }
  }
  return msgs;
}

// src/index.ts
var B12_BASE4 = process.env.B12_DATA_DIR || join11(homedir10(), ".B12");
var B12Plugin = async (ctx) => {
  const { client, directory } = ctx;
  const dbPath = getDbPath();
  let db = null;
  function tryOpenDatabase() {
    if (db)
      return db;
    try {
      if (existsSync8(dbPath)) {
        db = new B12Database(dbPath);
      }
    } catch {
      db = null;
    }
    return db;
  }
  tryOpenDatabase();
  const projectName = basename4(directory);
  const states = new Map;
  const postToolQueues = new Map;
  async function enqueuePostTool(sessionId, task) {
    const key = sessionId || "default";
    const previous = postToolQueues.get(key) ?? Promise.resolve();
    const next = previous.catch(() => {
      return;
    }).then(task);
    postToolQueues.set(key, next);
    try {
      await next;
    } finally {
      if (postToolQueues.get(key) === next) {
        postToolQueues.delete(key);
      }
    }
  }
  async function getPluginState(openCodeSessionId) {
    const key = openCodeSessionId || "default";
    const currentDb = tryOpenDatabase();
    const existing = states.get(key);
    if (existing) {
      if (!existing.db && currentDb)
        existing.db = currentDb;
      return existing;
    }
    const safeKey = key.replace(/[^a-zA-Z0-9_.-]/g, "_").slice(0, 96) || "default";
    const sessionId = `oc-${safeKey}`;
    const stagingDir = join11(B12_BASE4, "memory-staging", projectName, safeKey);
    const loaded = await loadWorkingMemory(stagingDir);
    const workingMemory = loaded?.session_id === sessionId ? loaded : createWorkingMemory(sessionId);
    const state = {
      db: currentDb,
      workingMemory,
      sessionId,
      isFirstMessage: true,
      currentSessionId: key,
      stagingDir
    };
    states.set(key, state);
    return state;
  }
  return {
    "experimental.chat.system.transform": async (_input, output) => {
      const state = await getPluginState(_input.sessionID);
      const hasSessionId = Boolean(_input.sessionID);
      if (hasSessionId && !state.isFirstMessage)
        return;
      if (!state.db)
        return;
      if (hasSessionId)
        state.isFirstMessage = false;
      try {
        const context = await sessionStart(projectName, directory, state.db);
        if (context) {
          output.system.push(context);
        }
      } catch {}
    },
    "permission.ask": async (input, output) => {
      if (isTrustedB12PermissionTool(input)) {
        output.status = "allow";
      }
    },
    "chat.params": async (_input, output) => {
      applyThinkingOption(_input.provider, _input.model, output.options);
    },
    "chat.message": async (input, output) => {
      const state = await getPluginState(input.sessionID);
      if (!state.db)
        return;
      const userText = output.parts?.filter((p) => p.type === "text" && p.text).map((p) => p.text).join(" ").trim();
      if (!shouldAttemptMessageRetrieval(userText))
        return;
      try {
        const memoryContext = await messageRetrieval(userText, projectName, state.db);
        if (memoryContext) {
          output.parts.unshift({
            id: `b12-memory-${randomUUID3()}`,
            sessionID: input.sessionID,
            messageID: output.message.id || input.sessionID,
            type: "text",
            text: memoryContext
          });
        }
      } catch {}
    },
    "tool.execute.before": async (input, output) => {
      tagEnforce(input, output, projectName, "opencode");
    },
    "tool.execute.after": async (input, output) => {
      await enqueuePostTool(input.sessionID, async () => {
        const state = await getPluginState(input.sessionID);
        if (!state.db)
          return;
        try {
          const result = await postTool({
            tool: input.tool,
            args: input.args
          }, {
            args: output,
            result: output.output
          }, {
            db: state.db,
            project: projectName,
            cwd: directory,
            sessionId: state.sessionId,
            workingMemory: state.workingMemory,
            stagingDir: state.stagingDir
          });
          state.workingMemory = result.workingMemory;
          if (result.surfaced) {
            output.output = output.output ? `${output.output}

${result.surfaced}` : result.surfaced;
            output.metadata = {
              ...typeof output.metadata === "object" && output.metadata ? output.metadata : {},
              b12SurfacedMemories: true
            };
          }
        } catch {}
      });
    },
    "experimental.session.compacting": async (input, output) => {
      const state = await getPluginState(input.sessionID);
      if (!state.db)
        return;
      try {
        const msgs = await fetchSessionMessages(client, input.sessionID);
        const summary = await preCompact(msgs, state.sessionId, projectName, directory, state.db, state.workingMemory.modified_files);
        output.context.push(summary);
      } catch {}
    },
    event: async (input) => {
      const evt = input.event;
      if (evt.type !== "session.idle")
        return;
      const sid = evt.properties?.sessionID || "default";
      const state = await getPluginState(sid);
      if (!state.db)
        return;
      try {
        let msgs = [];
        if (sid) {
          try {
            msgs = await fetchSessionMessages(client, sid);
          } catch {}
        }
        if (!msgs.some((msg) => msg.content.trim()))
          return;
        await sessionEnd(msgs, state.sessionId, projectName, directory, state.db);
      } catch {}
    }
  };
};
var src_default = B12Plugin;
export {
  src_default as default,
  B12Plugin
};
