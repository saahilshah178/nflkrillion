/**
 * Upstash Redis store. Every write path is a single Lua script (one round trip,
 * atomic), so two simultaneous submissions can never double count:
 *
 *   recordAnswer      1 round trip  (practice)
 *   claimDailyPlay    1 round trip  (order check + slot reservation + count)
 *   commitDailyPlay   1 round trip  (store result + day stats on the final play)
 *   getDailyProgress  1 round trip  (pipeline of two HGETALLs)
 *   getDayStats       1 round trip
 *
 * See keys.ts for the key schema.
 */
import { Redis } from "@upstash/redis";
import type { AnswerCounts } from "../scoring";
import type { AnswerResult } from "../types";
import {
  DAY_STATS_TTL_SECONDS,
  emptyByYards,
  keys,
  PENDING_PREFIX,
  PENDING_STALE_MS,
  PLAYER_DAY_TTL_SECONDS,
  SEEN_TTL_SECONDS,
} from "./keys";
import { clampYards } from "./memory";
import type {
  AnswerRecord,
  DailyClaim,
  DailyCommit,
  DailyCommitOutcome,
  DailyProgress,
  DayStats,
  GameStore,
} from "./types";

/** Shared Lua: count one answer once per (player, question). KEYS seen,counts,wrong; ARGV qid,entity,kind,ttl. */
const COUNT_LUA = `
local function count_answer(seen, counts, wrong, qid, entity, kind, ttl)
  if kind == 'none' or entity == '' then return end
  if redis.call('HSETNX', seen, qid, '1') == 1 then
    if kind == 'correct' then
      redis.call('HINCRBY', counts, entity, 1)
    else
      redis.call('HINCRBY', wrong, entity, 1)
    end
  end
  redis.call('EXPIRE', seen, ttl)
end
`;

const RECORD_SCRIPT = `${COUNT_LUA}
local before = redis.call('HGETALL', KEYS[2])
count_answer(KEYS[1], KEYS[2], KEYS[3], ARGV[1], ARGV[2], ARGV[3], ARGV[4])
return before
`;

/**
 * KEYS playerDay, seen, counts, wrong
 * ARGV playIndex, qid, entity, kind, seenTtl, nowMs, staleMs, dayTtl
 */
const CLAIM_SCRIPT = `${COUNT_LUA}
local idx = tonumber(ARGV[1])
local cur = redis.call('HGET', KEYS[1], ARGV[1])
if cur then
  if string.sub(cur, 1, 2) ~= '${PENDING_PREFIX}' then return {'answered', cur} end
  if tonumber(ARGV[6]) - tonumber(string.sub(cur, 3)) < tonumber(ARGV[7]) then return {'pending'} end
end
local previous = {}
if idx > 0 then
  local fields = {}
  for i = 0, idx - 1 do fields[#fields + 1] = tostring(i) end
  local vals = redis.call('HMGET', KEYS[1], unpack(fields))
  for i = 1, idx do
    local v = vals[i]
    if (not v) or string.sub(v, 1, 2) == '${PENDING_PREFIX}' then return {'order', tostring(i - 1)} end
    previous[i] = v
  end
end
redis.call('HSET', KEYS[1], ARGV[1], '${PENDING_PREFIX}' .. ARGV[6])
redis.call('EXPIRE', KEYS[1], ARGV[8])
local before = redis.call('HGETALL', KEYS[3])
count_answer(KEYS[2], KEYS[3], KEYS[4], ARGV[2], ARGV[3], ARGV[4], ARGV[5])
return {'claimed', before, previous}
`;

/**
 * KEYS playerDay, dayStats
 * ARGV playIndex, resultJson, finalYards ('' when not final), dayTtl, statsTtl
 */
const COMMIT_SCRIPT = `
local stored = ARGV[2]
local cur = redis.call('HGET', KEYS[1], ARGV[1])
if cur and string.sub(cur, 1, 2) ~= '${PENDING_PREFIX}' then
  stored = cur
else
  redis.call('HSET', KEYS[1], ARGV[1], ARGV[2])
  redis.call('EXPIRE', KEYS[1], ARGV[4])
end
if ARGV[3] == '' then return {stored} end
if redis.call('HSETNX', KEYS[1], 'done', ARGV[3]) == 1 then
  redis.call('HINCRBY', KEYS[2], 'n', 1)
  redis.call('HINCRBY', KEYS[2], 'sum', ARGV[3])
  redis.call('HINCRBY', KEYS[2], 'y' .. ARGV[3], 1)
  redis.call('EXPIRE', KEYS[2], ARGV[5])
end
return {stored, redis.call('HGETALL', KEYS[2])}
`;

/** Upstash returns HGETALL as a flat [k, v, k, v] array when deserialization is off; accept an object too. */
export function hashFromReply(reply: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (Array.isArray(reply)) {
    for (let i = 0; i + 1 < reply.length; i += 2) out[String(reply[i])] = String(reply[i + 1]);
  } else if (reply && typeof reply === "object") {
    for (const [k, v] of Object.entries(reply)) out[k] = typeof v === "string" ? v : JSON.stringify(v);
  }
  return out;
}

function countsFromReply(reply: unknown): AnswerCounts {
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(hashFromReply(reply))) out[k] = Number(v) || 0;
  return out;
}

function statsFromHash(hash: Record<string, string>): DayStats {
  const byYards = emptyByYards();
  for (let y = 0; y < byYards.length; y++) byYards[y] = Number(hash[`y${y}`]) || 0;
  return { players: Number(hash.n) || 0, totalYards: Number(hash.sum) || 0, byYards };
}

function parseResult(raw: unknown): AnswerResult | null {
  if (typeof raw !== "string" || raw.startsWith(PENDING_PREFIX)) return null;
  try {
    return JSON.parse(raw) as AnswerResult;
  } catch {
    return null;
  }
}

export interface RedisStoreOptions {
  url: string;
  token: string;
  /** Per-request timeout so an unreachable Redis fails fast and the caller can fall back. */
  timeoutMs?: number;
}

export class RedisStore implements GameStore {
  readonly kind = "redis" as const;
  private readonly redis: Redis;
  private readonly record;
  private readonly claim;
  private readonly commit;

  constructor(opts: RedisStoreOptions, private readonly now: () => number = Date.now) {
    const timeoutMs = opts.timeoutMs ?? 2500;
    this.redis = new Redis({
      url: opts.url,
      token: opts.token,
      automaticDeserialization: false,
      enableTelemetry: false,
      retry: { retries: 1, backoff: () => 50 },
      signal: () => AbortSignal.timeout(timeoutMs),
    });
    this.record = this.redis.createScript<unknown>(RECORD_SCRIPT);
    this.claim = this.redis.createScript<unknown>(CLAIM_SCRIPT);
    this.commit = this.redis.createScript<unknown>(COMMIT_SCRIPT);
  }

  async recordAnswer(r: AnswerRecord): Promise<AnswerCounts> {
    const reply = await this.record.exec(
      [keys.seen(r.playerId), keys.counts(r.questionId), keys.wrong(r.questionId)],
      [r.questionId, r.entityId ?? "", r.kind, String(SEEN_TTL_SECONDS)],
    );
    return countsFromReply(reply);
  }

  async claimDailyPlay(date: string, playIndex: number, r: AnswerRecord): Promise<DailyClaim> {
    const reply = (await this.claim.exec(
      [keys.playerDay(date, r.playerId), keys.seen(r.playerId), keys.counts(r.questionId), keys.wrong(r.questionId)],
      [
        String(playIndex),
        r.questionId,
        r.entityId ?? "",
        r.kind,
        String(SEEN_TTL_SECONDS),
        String(this.now()),
        String(PENDING_STALE_MS),
        String(PLAYER_DAY_TTL_SECONDS),
      ],
    )) as unknown[];
    switch (reply[0]) {
      case "answered": {
        const result = parseResult(reply[1]);
        if (!result) throw new Error("unreadable stored result");
        return { status: "answered", result };
      }
      case "pending":
        return { status: "pending" };
      case "order":
        return { status: "out-of-order", nextIndex: Number(reply[1]) };
      case "claimed": {
        const previous = ((reply[2] as unknown[]) ?? []).map(parseResult);
        if (previous.some((p) => p === null)) throw new Error("unreadable stored result");
        return { status: "claimed", countsBefore: countsFromReply(reply[1]), previous: previous as AnswerResult[] };
      }
      default:
        throw new Error(`unexpected claim reply ${JSON.stringify(reply)}`);
    }
  }

  async commitDailyPlay(c: DailyCommit): Promise<DailyCommitOutcome> {
    const finalYards = c.finalTotalYards === null ? "" : String(clampYards(c.finalTotalYards));
    const reply = (await this.commit.exec(
      [keys.playerDay(c.date, c.playerId), keys.dayStats(c.date)],
      [
        String(c.playIndex),
        JSON.stringify(c.result),
        finalYards,
        String(PLAYER_DAY_TTL_SECONDS),
        String(DAY_STATS_TTL_SECONDS),
      ],
    )) as unknown[];
    const result = parseResult(reply[0]) ?? c.result;
    const stats = reply.length > 1 ? statsFromHash(hashFromReply(reply[1])) : null;
    return { result, stats };
  }

  async getDailyProgress(date: string, playerId: string): Promise<DailyProgress> {
    const p = this.redis.pipeline();
    p.hgetall(keys.playerDay(date, playerId));
    p.hgetall(keys.dayStats(date));
    const [dayReply, statsReply] = await p.exec<[unknown, unknown]>();
    const day = hashFromReply(dayReply);
    const results: (AnswerResult | null)[] = [];
    for (const [field, value] of Object.entries(day)) {
      const parsed = /^\d$/.test(field) ? parseResult(value) : null;
      if (parsed) results[Number(field)] = parsed;
    }
    const done = day.done === undefined ? null : Number(day.done);
    return {
      results: Array.from(results, (r) => r ?? null),
      finishedYards: done === null || Number.isNaN(done) ? null : done,
      stats: statsFromHash(hashFromReply(statsReply)),
    };
  }

  async getDayStats(date: string): Promise<DayStats> {
    return statsFromHash(hashFromReply(await this.redis.hgetall(keys.dayStats(date))));
  }

  async getCounts(questionId: string): Promise<AnswerCounts> {
    return countsFromReply(await this.redis.hgetall(keys.counts(questionId)));
  }
}
