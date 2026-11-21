import { DRIVE_RESULTS, driveResultForYards, TIERS } from "../game";
import type { DriveResultKey, TierKey } from "../types";
import type { HistoryEntry } from "./storage";

export interface PlayerStats {
  drives: number;
  averageYards: number;
  bestDrive: HistoryEntry | null;
  touchdowns: number;
  currentStreak: number;
  bestStreak: number;
  results: { key: DriveResultKey; label: string; count: number }[];
  tiers: { key: TierKey; label: string; count: number; yards: number }[];
  totalPlays: number;
}

const DAY = 86_400_000;
const dayNum = (date: string) => Math.round(Date.parse(`${date}T00:00:00Z`) / DAY);

export function computeStats(history: HistoryEntry[], today: string): PlayerStats {
  const days = [...new Set(history.map((h) => dayNum(h.date)))].sort((a, b) => a - b);
  let best = 0;
  let run = 0;
  for (let i = 0; i < days.length; i++) {
    run = i > 0 && days[i] === days[i - 1] + 1 ? run + 1 : 1;
    best = Math.max(best, run);
  }
  let current = 0;
  const t = dayNum(today);
  const last = days[days.length - 1];
  if (last === t || last === t - 1) {
    current = 1;
    for (let i = days.length - 1; i > 0 && days[i - 1] === days[i] - 1; i--) current++;
  }

  const results = DRIVE_RESULTS.map((r) => ({ key: r.key, label: r.label, count: 0 }));
  const tiers = TIERS.map((t) => ({ key: t.key, label: t.label, count: 0, yards: 0 }));
  let total = 0;
  let bestDrive: HistoryEntry | null = null;
  let totalPlays = 0;
  for (const h of history) {
    total += h.totalYards;
    if (!bestDrive || h.totalYards > bestDrive.totalYards) bestDrive = h;
    const key = driveResultForYards(h.totalYards).key;
    results.find((r) => r.key === key)!.count++;
    for (const p of h.plays) {
      const tier = tiers.find((x) => x.key === p.tier);
      if (tier) {
        tier.count++;
        tier.yards += p.yards;
      }
      totalPlays++;
    }
  }
  return {
    drives: history.length,
    averageYards: history.length ? total / history.length : 0,
    bestDrive,
    touchdowns: results.find((r) => r.key === "touchdown")!.count,
    currentStreak: current,
    bestStreak: best,
    results,
    tiers,
    totalPlays,
  };
}
