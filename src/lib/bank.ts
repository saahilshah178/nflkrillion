/**
 * Question bank and entity universe access (server only).
 *
 * Reads `data/bank` + `data/universe` when `data/bank/manifest.json` exists and
 * falls back to `data/fixtures/{bank,universe}` otherwise. `GO_LONG_DATA_DIR`
 * (a directory containing `bank/` and `universe/`) overrides both; tests use it
 * to pin the fixtures.
 *
 * Everything is loaded lazily and cached for the life of the process:
 *  - the manifest (small) on first use,
 *  - shards one at a time, when a question in them is needed,
 *  - universe files one entity type at a time, as id -> { name, fame }.
 * A cold answer submission therefore reads the manifest, one shard and one
 * universe file (always the one of the question's own entity type).
 *
 * The files are bundled into the serverless functions through
 * `outputFileTracingIncludes` in next.config.ts.
 */
import { existsSync, promises as fs } from "node:fs";
import path from "node:path";
import { encodeAccept } from "./accept";
import type {
  BankManifestFile,
  BankQuestion,
  BankShardFile,
  EntityId,
  EntityType,
  ManifestEntry,
  PlayPrompt,
  PlayerUniverseFile,
  SimpleUniverseFile,
} from "./types";

export interface DataPaths {
  bankDir: string;
  universeDir: string;
  source: "generated" | "fixtures" | "env";
}

export interface ManifestIndex {
  version: string;
  entries: readonly ManifestEntry[];
  byId: ReadonlyMap<string, ManifestEntry>;
}

export interface EntityInfo {
  name: string;
  fame: number;
}

export type DailyOverrides = Readonly<Record<string, readonly string[]>>;

const ENTITY_FILES: Record<EntityType, string> = {
  player: "players.json",
  team: "teams.json",
  coach: "coaches.json",
  college: "colleges.json",
  superbowl: "superbowls.json",
};

interface BankCache {
  paths?: DataPaths;
  manifest?: Promise<ManifestIndex>;
  shards: Map<number, Promise<Map<string, BankQuestion>>>;
  universe: Map<EntityType, Promise<Map<EntityId, EntityInfo>>>;
  overrides?: Promise<DailyOverrides>;
}

let cache: BankCache = { shards: new Map(), universe: new Map() };

/** Drop every cached file (tests, or after swapping data on disk). */
export function resetBankCache(): void {
  cache = { shards: new Map(), universe: new Map() };
}

export function dataPaths(): DataPaths {
  if (cache.paths) return cache.paths;
  const fromEnv = process.env.GO_LONG_DATA_DIR;
  let paths: DataPaths;
  if (fromEnv) {
    paths = { bankDir: join(fromEnv, "bank"), universeDir: join(fromEnv, "universe"), source: "env" };
  } else {
    const data = join(process.cwd(), "data");
    const generated = join(data, "bank");
    paths = existsSync(/*turbopackIgnore: true*/ join(generated, "manifest.json"))
      ? { bankDir: generated, universeDir: join(data, "universe"), source: "generated" }
      : {
          bankDir: join(data, "fixtures", "bank"),
          universeDir: join(data, "fixtures", "universe"),
          source: "fixtures",
        };
  }
  cache.paths = paths;
  return paths;
}

/**
 * Every data path goes through here. The ignore comment stops Turbopack from
 * tracing the whole project because of the dynamic path; the data files are
 * included explicitly via outputFileTracingIncludes in next.config.ts.
 */
function join(...parts: string[]): string {
  return path.join(/*turbopackIgnore: true*/ ...parts);
}

async function readJson<T>(file: string): Promise<T> {
  return JSON.parse(await fs.readFile(/*turbopackIgnore: true*/ file, "utf8")) as T;
}

/** Cache a promise, but forget it if it rejects so a transient failure can be retried. */
function remember<K, V>(map: Map<K, Promise<V>>, key: K, load: () => Promise<V>): Promise<V> {
  const hit = map.get(key);
  if (hit) return hit;
  const p = load();
  map.set(key, p);
  p.catch(() => map.delete(key));
  return p;
}

export function getManifest(): Promise<ManifestIndex> {
  if (!cache.manifest) {
    const p = readJson<BankManifestFile>(join(dataPaths().bankDir, "manifest.json")).then((file) => {
      const byId = new Map<string, ManifestEntry>();
      for (const q of file.questions) byId.set(q.id, q);
      return { version: file.version, entries: file.questions, byId };
    });
    cache.manifest = p;
    p.catch(() => {
      if (cache.manifest === p) cache.manifest = undefined;
    });
  }
  return cache.manifest;
}

function loadShard(shard: number): Promise<Map<string, BankQuestion>> {
  return remember(cache.shards, shard, async () => {
    if (!Number.isInteger(shard) || shard < 0) throw new Error(`invalid shard number ${shard}`);
    const file = await readJson<BankShardFile>(join(dataPaths().bankDir, "shards", `${shard}.json`));
    const byId = new Map<string, BankQuestion>();
    for (const q of file.questions) byId.set(q.id, q);
    return byId;
  });
}

/** A full question (with answers) by id, or null when it is not in the bank. */
export async function getQuestion(id: string): Promise<BankQuestion | null> {
  const entry = (await getManifest()).byId.get(id);
  if (!entry) return null;
  const question = (await loadShard(entry.shard)).get(id);
  if (!question) {
    console.error(`[bank] question ${id} is in the manifest but not in shard ${entry.shard}`);
    return null;
  }
  return question;
}

/** `PlayPrompt.accept` per question object: a question lives as long as its shard is cached. */
const acceptCache = new WeakMap<BankQuestion, string>();

/** The membership filter the browser gets for a question (lib/accept.ts). */
export function acceptFilter(q: BankQuestion): string {
  let accept = acceptCache.get(q);
  if (accept === undefined) {
    accept = encodeAccept(
      q.id,
      q.answers.map(([id]) => id),
    );
    acceptCache.set(q, accept);
  }
  return accept;
}

export function toPlayPrompt(q: BankQuestion): PlayPrompt {
  return {
    id: q.id,
    prompt: q.prompt,
    note: q.note,
    category: q.category,
    entityType: q.entityType,
    difficulty: q.difficulty,
    accept: acceptFilter(q),
    hailMary: Boolean(q.hailMary),
  };
}

export function getEntities(type: EntityType): Promise<Map<EntityId, EntityInfo>> {
  return remember(cache.universe, type, async () => {
    const file = await readJson<PlayerUniverseFile | SimpleUniverseFile>(
      join(dataPaths().universeDir, ENTITY_FILES[type]),
    );
    const cols = file.cols as readonly string[];
    const nameAt = cols.indexOf("name");
    const fameAt = cols.indexOf("fame");
    const map = new Map<EntityId, EntityInfo>();
    for (const row of file.rows as readonly (readonly unknown[])[]) {
      const id = String(row[0]);
      const fame = Number(row[fameAt]);
      map.set(id, { name: String(row[nameAt]), fame: Number.isFinite(fame) ? fame : 0 });
    }
    return map;
  });
}

/**
 * `<bankDir>/daily-overrides.json`: `{ "YYYY-MM-DD": ["id", x5] }`. Missing file
 * means no overrides; a malformed file is logged and ignored. Entries are
 * validated against the manifest by the daily scheduler.
 */
export function getDailyOverrides(): Promise<DailyOverrides> {
  if (!cache.overrides) {
    cache.overrides = (async () => {
      const file = join(dataPaths().bankDir, "daily-overrides.json");
      let raw: string;
      try {
        raw = await fs.readFile(/*turbopackIgnore: true*/ file, "utf8");
      } catch {
        return {};
      }
      try {
        const parsed: unknown = JSON.parse(raw);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not an object");
        const out: Record<string, string[]> = {};
        for (const [date, ids] of Object.entries(parsed as Record<string, unknown>)) {
          if (Array.isArray(ids) && ids.every((x) => typeof x === "string")) out[date] = ids as string[];
        }
        return out;
      } catch (err) {
        console.error(`[bank] ignoring malformed ${file}:`, err);
        return {};
      }
    })();
  }
  return cache.overrides;
}
