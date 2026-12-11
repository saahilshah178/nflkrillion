/**
 * In-process store: the fallback when no Redis is configured (dev, tests) and
 * when Redis is unreachable. Each method runs synchronously between awaits, so
 * it is atomic within the process. Data lives as long as the process; TTLs are
 * not enforced.
 */
import type { AnswerCounts } from "../scoring";
import type { AnswerResult } from "../types";
import { emptyByYards, PENDING_STALE_MS } from "./keys";
import type {
  AnswerRecord,
  DailyClaim,
  DailyCommit,
  DailyCommitOutcome,
  DailyProgress,
  DayStats,
  GameStore,
} from "./types";

type Slot = { kind: "pending"; since: number } | { kind: "result"; result: AnswerResult };

interface PlayerDay {
  slots: Map<number, Slot>;
  done: number | null;
}

export class MemoryStore implements GameStore {
  readonly kind = "memory" as const;
  private counts = new Map<string, Map<string, number>>();
  private wrong = new Map<string, Map<string, number>>();
  private seen = new Map<string, Set<string>>();
  private playerDays = new Map<string, PlayerDay>();
  private dayStats = new Map<string, DayStats>();

  constructor(private readonly now: () => number = Date.now) {}

  private countsOf(questionId: string): AnswerCounts {
    return Object.fromEntries(this.counts.get(questionId) ?? []);
  }

  private count(record: AnswerRecord): void {
    if (record.kind === "none" || record.entityId === null) return;
    let seen = this.seen.get(record.playerId);
    if (!seen) this.seen.set(record.playerId, (seen = new Set()));
    if (seen.has(record.questionId)) return;
    seen.add(record.questionId);
    const table = record.kind === "correct" ? this.counts : this.wrong;
    let hash = table.get(record.questionId);
    if (!hash) table.set(record.questionId, (hash = new Map()));
    hash.set(record.entityId, (hash.get(record.entityId) ?? 0) + 1);
  }

  async recordAnswer(record: AnswerRecord): Promise<AnswerCounts> {
    const before = this.countsOf(record.questionId);
    this.count(record);
    return before;
  }

  private playerDay(date: string, playerId: string): PlayerDay {
    const key = `${date}|${playerId}`;
    let day = this.playerDays.get(key);
    if (!day) this.playerDays.set(key, (day = { slots: new Map(), done: null }));
    return day;
  }

  async claimDailyPlay(date: string, playIndex: number, record: AnswerRecord): Promise<DailyClaim> {
    const day = this.playerDay(date, record.playerId);
    const now = this.now();
    const current = day.slots.get(playIndex);
    if (current?.kind === "result") return { status: "answered", result: current.result };
    if (current?.kind === "pending" && now - current.since < PENDING_STALE_MS) return { status: "pending" };
    const previous: AnswerResult[] = [];
    for (let i = 0; i < playIndex; i++) {
      const slot = day.slots.get(i);
      if (slot?.kind !== "result") return { status: "out-of-order", nextIndex: i };
      previous.push(slot.result);
    }
    day.slots.set(playIndex, { kind: "pending", since: now });
    const countsBefore = this.countsOf(record.questionId);
    this.count(record);
    return { status: "claimed", countsBefore, previous };
  }

  private stats(date: string): DayStats {
    let stats = this.dayStats.get(date);
    if (!stats) this.dayStats.set(date, (stats = { players: 0, totalYards: 0, byYards: emptyByYards() }));
    return stats;
  }

  async commitDailyPlay(commit: DailyCommit): Promise<DailyCommitOutcome> {
    const day = this.playerDay(commit.date, commit.playerId);
    const current = day.slots.get(commit.playIndex);
    let result = commit.result;
    if (current?.kind === "result") result = current.result;
    else day.slots.set(commit.playIndex, { kind: "result", result });
    if (commit.finalTotalYards === null) return { result, stats: null };
    const stats = this.stats(commit.date);
    if (day.done === null) {
      const yards = clampYards(commit.finalTotalYards);
      day.done = yards;
      stats.players += 1;
      stats.totalYards += yards;
      stats.byYards[yards] += 1;
    }
    return { result, stats: cloneStats(stats) };
  }

  async getDailyProgress(date: string, playerId: string): Promise<DailyProgress> {
    const day = this.playerDays.get(`${date}|${playerId}`);
    const results: (AnswerResult | null)[] = [];
    if (day) {
      for (const [i, slot] of day.slots) if (slot.kind === "result") results[i] = slot.result;
    }
    return {
      results: Array.from(results, (r) => r ?? null),
      finishedYards: day?.done ?? null,
      stats: await this.getDayStats(date),
    };
  }

  async getCounts(questionId: string): Promise<AnswerCounts> {
    return this.countsOf(questionId);
  }

  async getDayStats(date: string): Promise<DayStats> {
    const stats = this.dayStats.get(date);
    return stats ? cloneStats(stats) : { players: 0, totalYards: 0, byYards: emptyByYards() };
  }
}

export function clampYards(yards: number): number {
  const max = emptyByYards().length - 1;
  return Math.min(max, Math.max(0, Math.round(yards)));
}

function cloneStats(s: DayStats): DayStats {
  return { players: s.players, totalYards: s.totalYards, byYards: [...s.byYards] };
}
