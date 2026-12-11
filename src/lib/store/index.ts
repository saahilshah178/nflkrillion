/**
 * Store selection. Upstash Redis when KV_REST_API_URL + KV_REST_API_TOKEN (or
 * UPSTASH_REDIS_REST_URL + UPSTASH_REDIS_REST_TOKEN) are set, process memory
 * otherwise. The Redis store is wrapped so that if Redis is unreachable each
 * call falls back to the in-memory store (logged): players are still graded
 * (from priors / local counts) and never see a 500 because storage failed.
 */
import { MemoryStore } from "./memory";
import { RedisStore } from "./redis";
import type { GameStore } from "./types";

export type { AnswerRecord, CountKind, DailyClaim, DailyProgress, DayStats, GameStore } from "./types";
export { MemoryStore } from "./memory";

/** Calls the primary store; on any error logs it and uses the fallback for that call. */
export class FallbackStore implements GameStore {
  readonly kind: GameStore["kind"];
  private lastLog = 0;

  constructor(
    private readonly primary: GameStore,
    private readonly fallback: GameStore,
  ) {
    this.kind = primary.kind;
  }

  private async run<T>(op: string, call: (s: GameStore) => Promise<T>): Promise<T> {
    try {
      return await call(this.primary);
    } catch (err) {
      const now = Date.now();
      if (now - this.lastLog > 10_000) {
        this.lastLog = now;
        console.error(`[store] ${this.primary.kind} ${op} failed; using in-memory fallback:`, err);
      }
      return call(this.fallback);
    }
  }

  recordAnswer: GameStore["recordAnswer"] = (r) => this.run("recordAnswer", (s) => s.recordAnswer(r));
  claimDailyPlay: GameStore["claimDailyPlay"] = (d, i, r) => this.run("claimDailyPlay", (s) => s.claimDailyPlay(d, i, r));
  commitDailyPlay: GameStore["commitDailyPlay"] = (c) => this.run("commitDailyPlay", (s) => s.commitDailyPlay(c));
  getDailyProgress: GameStore["getDailyProgress"] = (d, p) => this.run("getDailyProgress", (s) => s.getDailyProgress(d, p));
  getDayStats: GameStore["getDayStats"] = (d) => this.run("getDayStats", (s) => s.getDayStats(d));
  getCounts: GameStore["getCounts"] = (q) => this.run("getCounts", (s) => s.getCounts(q));
}

function redisConfig(): { url: string; token: string } | null {
  const env = process.env;
  if (env.KV_REST_API_URL && env.KV_REST_API_TOKEN) return { url: env.KV_REST_API_URL, token: env.KV_REST_API_TOKEN };
  if (env.UPSTASH_REDIS_REST_URL && env.UPSTASH_REDIS_REST_TOKEN) {
    return { url: env.UPSTASH_REDIS_REST_URL, token: env.UPSTASH_REDIS_REST_TOKEN };
  }
  return null;
}

// Module-level singletons on globalThis so they survive dev hot reloads.
const g = globalThis as typeof globalThis & { __goLongStore?: GameStore; __goLongMemoryStore?: MemoryStore };

function memoryStore(): MemoryStore {
  return (g.__goLongMemoryStore ??= new MemoryStore());
}

export function getStore(): GameStore {
  if (!g.__goLongStore) {
    const config = redisConfig();
    g.__goLongStore = config ? new FallbackStore(new RedisStore(config), memoryStore()) : memoryStore();
  }
  return g.__goLongStore;
}

/** Replace the process store (tests). Pass undefined to go back to environment-based selection. */
export function setStoreForTesting(store: GameStore | undefined): void {
  g.__goLongStore = store;
  if (!store) g.__goLongMemoryStore = undefined;
}
