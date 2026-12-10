/** Drive summaries and day statistics. Pure. */
import { driveResultForYards, gameNumberFor } from "./game";
import type { DayStats } from "./store/types";
import type { AnswerResult, DayStatsResponse, DriveSummary } from "./types";

/** beatPct and averageYards stay null until this many players have finished the day. */
export const MIN_PLAYERS_FOR_STATS = 5;
export const HISTOGRAM_BUCKETS = 21;

export function totalYardsOf(results: readonly (AnswerResult | null)[]): number {
  return results.reduce((sum, r) => sum + (r?.yards ?? 0), 0);
}

export function averageYards(stats: DayStats): number | null {
  if (stats.players < MIN_PLAYERS_FOR_STATS) return null;
  return Math.round((stats.totalYards / stats.players) * 10) / 10;
}

/**
 * Share of the *other* finished players this player out-gained (strictly
 * fewer yards), 0..1. Null until MIN_PLAYERS_FOR_STATS players have finished.
 */
export function beatPct(stats: DayStats, totalYards: number): number | null {
  if (stats.players < MIN_PLAYERS_FOR_STATS) return null;
  let below = 0;
  for (let y = 0; y < Math.min(totalYards, stats.byYards.length); y++) below += stats.byYards[y];
  return Math.min(1, below / (stats.players - 1));
}

/** 21 buckets of 5 yards: [0-4, 5-9, ..., 95-99, 100 or more]. */
export function histogram(stats: DayStats): number[] {
  const out = new Array<number>(HISTOGRAM_BUCKETS).fill(0);
  stats.byYards.forEach((n, y) => {
    out[Math.min(HISTOGRAM_BUCKETS - 1, Math.floor(y / 5))] += n;
  });
  return out;
}

export function buildDriveSummary(date: string, totalYards: number, stats: DayStats): DriveSummary {
  return {
    date,
    number: gameNumberFor(date),
    totalYards,
    result: driveResultForYards(totalYards).key,
    players: Math.max(1, stats.players),
    beatPct: beatPct(stats, totalYards),
    averageYards: averageYards(stats),
  };
}

export function buildDayStatsResponse(date: string, stats: DayStats): DayStatsResponse {
  return {
    date,
    number: gameNumberFor(date),
    players: stats.players,
    averageYards: averageYards(stats),
    histogram: histogram(stats),
  };
}
