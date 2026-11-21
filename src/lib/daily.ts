/**
 * Daily question selection.
 *
 * Every server computes the same five questions for a date from the manifest
 * alone (plus the optional overrides file). The schedule is built by walking
 * forward from GAME_EPOCH one day at a time, so constraints that depend on
 * history (no repeats within 120 days, families at most about once a week) are
 * enforced identically everywhere. The walk is memoised per process.
 *
 * Each slot takes the candidate with the lowest (penalty, hash(date, id), id).
 * The penalty encodes the rules in priority order, so when the bank is too
 * small to satisfy everything (the fixtures have 8 questions) the selection
 * degrades gracefully instead of failing:
 *
 *   1. no question repeats within QUESTION_COOLDOWN_DAYS (least recent wins if forced)
 *   2. five different families in a day
 *   3. quality >= DAILY_MIN_QUALITY (higher quality wins if forced)
 *   4. at most one non-player question per day
 *   5. at least four different categories per day (at most one shared category)
 *   6. no family used within FAMILY_COOLDOWN_DAYS
 *   7. the difficulty ramp SLOT_DIFFICULTIES (closest difficulty wins if forced)
 *
 * Stability: the tie-break is a hash of the date and the question id, never an
 * array position, so reordering the manifest or adding questions that are not
 * eligible changes nothing, and adding eligible questions changes a day only
 * if a new question beats that day's pick for a slot. Limit of the guarantee:
 * once one day changes, later days can shift too, because the cooldowns see a
 * different history. To make already-played days immutable across a bank
 * rebuild, freeze them into `data/bank/daily-overrides.json` with
 * `npm run daily:freeze` (overrides always win, and they feed the history).
 */
import { getDailyOverrides, getManifest, type DailyOverrides, type ManifestIndex } from "./bank";
import { dateForDayIndex, dayIndexFor, isStrictDate } from "./dates";
import { PLAYS_PER_DRIVE } from "./game";
import { hashString, mix2 } from "./hash";
import type { ManifestEntry } from "./types";

export const DAILY_MIN_QUALITY = 70;
export const QUESTION_COOLDOWN_DAYS = 120;
export const FAMILY_COOLDOWN_DAYS = 7;
/** Allowed difficulties per play, easiest first. */
export const SLOT_DIFFICULTIES: readonly (readonly number[])[] = [[1, 2], [2], [3], [3, 4], [4]];

// Penalty tiers. Each tier dominates the sum of every tier below it.
const P_REPEAT = 1e13;
const P_REPEAT_PER_DAY = 1e10;
const P_SAME_FAMILY_TODAY = 1e10 / 2; // still far above all lower tiers combined
const P_LOW_QUALITY = 1e8;
const P_LOW_QUALITY_PER_POINT = 1e6;
const P_EXTRA_NON_PLAYER = 1e7 / 2;
const P_CATEGORY = 1e6 / 2;
const P_FAMILY_RECENT = 1e4;
const P_FAMILY_RECENT_PER_DAY = 1e3;
const P_DIFFICULTY = 5e3;

interface Candidate {
  entry: ManifestEntry;
  hash: number;
  /** Dense integer keys so the hot loop does no string hashing. */
  index: number;
  family: number;
  category: number;
}

/** Day number meaning "never used". */
const NEVER = -1_000_000;

export interface DailyScheduler {
  /** Question ids for a 0-based day index (game number - 1). */
  picksForDay(dayIndex: number): readonly string[];
  picksForDate(date: string): readonly string[];
}

function difficultyDistance(difficulty: number, slot: readonly number[]): number {
  let best = Infinity;
  for (const d of slot) best = Math.min(best, Math.abs(d - difficulty));
  return best;
}

/** Overrides that name exactly five distinct questions present in the manifest. */
function validOverrides(overrides: DailyOverrides, byId: ReadonlyMap<string, ManifestEntry>): Map<number, string[]> {
  const out = new Map<number, string[]>();
  for (const [date, ids] of Object.entries(overrides)) {
    const ok =
      isStrictDate(date) &&
      dayIndexFor(date) >= 0 &&
      ids.length === PLAYS_PER_DRIVE &&
      new Set(ids).size === ids.length &&
      ids.every((id) => byId.has(id));
    if (ok) out.set(dayIndexFor(date), [...ids]);
    else console.warn(`[daily] ignoring invalid override for ${date}`);
  }
  return out;
}

export function createDailyScheduler(entries: readonly ManifestEntry[], overrides: DailyOverrides = {}): DailyScheduler {
  const byId = new Map<string, ManifestEntry>();
  for (const e of entries) if (!byId.has(e.id)) byId.set(e.id, e);
  const familyIds = new Map<string, number>();
  const categoryIds = new Map<string, number>();
  const dense = (map: Map<string, number>, key: string) => {
    let v = map.get(key);
    if (v === undefined) map.set(key, (v = map.size));
    return v;
  };
  const candidates: Candidate[] = [...byId.values()].map((entry, index) => ({
    entry,
    hash: hashString(entry.id),
    index,
    family: dense(familyIds, entry.family),
    category: dense(categoryIds, entry.category),
  }));
  const candidateById = new Map(candidates.map((c) => [c.entry.id, c]));
  const byDifficulty = new Map<number, Candidate[]>();
  for (const c of candidates) {
    const list = byDifficulty.get(c.entry.difficulty) ?? [];
    list.push(c);
    byDifficulty.set(c.entry.difficulty, list);
  }
  const eligible = candidates.filter((c) => c.entry.quality >= DAILY_MIN_QUALITY);
  const ineligible = candidates.filter((c) => c.entry.quality < DAILY_MIN_QUALITY);
  const fixed = validOverrides(overrides, byId);

  const days: string[][] = [];
  const lastQuestionDay = new Int32Array(candidates.length).fill(NEVER);
  const lastFamilyDay = new Int32Array(familyIds.size).fill(NEVER);

  function record(day: number, ids: readonly string[]) {
    for (const id of ids) {
      const c = candidateById.get(id);
      if (!c) continue;
      lastQuestionDay[c.index] = day;
      lastFamilyDay[c.family] = day;
    }
  }

  /** What the picks made so far today imply for the next slot; computed once per slot. */
  interface DayContext {
    day: number;
    slot: readonly number[];
    families: Uint8Array;
    categories: Uint8Array;
    hasNonPlayer: boolean;
    /** Two picks already share a category. */
    hasSharedCategory: boolean;
  }

  function context(day: number, slot: readonly number[], picks: readonly Candidate[]): DayContext {
    const families = new Uint8Array(familyIds.size);
    const categories = new Uint8Array(categoryIds.size);
    let hasNonPlayer = false;
    let distinct = 0;
    for (const q of picks) {
      families[q.family] = 1;
      if (!categories[q.category]) distinct++;
      categories[q.category] = 1;
      if (q.entry.entityType !== "player") hasNonPlayer = true;
    }
    return { day, slot, families, categories, hasNonPlayer, hasSharedCategory: distinct < picks.length };
  }

  function penalty(c: Candidate, ctx: DayContext): number {
    const e = c.entry;
    let p = 0;
    const sinceQ = ctx.day - lastQuestionDay[c.index];
    if (sinceQ < QUESTION_COOLDOWN_DAYS) p += P_REPEAT + (QUESTION_COOLDOWN_DAYS - sinceQ) * P_REPEAT_PER_DAY;
    if (ctx.families[c.family]) p += P_SAME_FAMILY_TODAY;
    if (e.quality < DAILY_MIN_QUALITY) p += P_LOW_QUALITY + (DAILY_MIN_QUALITY - e.quality) * P_LOW_QUALITY_PER_POINT;
    if (ctx.hasNonPlayer && e.entityType !== "player") p += P_EXTRA_NON_PLAYER;
    // A day may share one category between two plays (>= 4 distinct of 5), not more.
    if (ctx.hasSharedCategory && ctx.categories[c.category]) p += P_CATEGORY;
    const sinceF = ctx.day - lastFamilyDay[c.family];
    if (sinceF < FAMILY_COOLDOWN_DAYS) p += P_FAMILY_RECENT + (FAMILY_COOLDOWN_DAYS - sinceF) * P_FAMILY_RECENT_PER_DAY;
    const dist = difficultyDistance(e.difficulty, ctx.slot);
    if (dist > 0) p += P_DIFFICULTY * dist * dist;
    return p;
  }

  interface Best {
    score: number;
    hash: number;
    candidate: Candidate;
  }

  /** Lowest (penalty, hash, id) wins. */
  function better(score: number, hash: number, id: string, best: Best | null): boolean {
    if (!best) return true;
    if (score !== best.score) return score < best.score;
    if (hash !== best.hash) return hash < best.hash;
    return id < best.candidate.entry.id;
  }

  function pickDay(day: number): string[] {
    const daySeed = hashString(`go-long:daily:${dateForDayIndex(day)}`);
    const picks: Candidate[] = [];
    const taken = new Uint8Array(candidates.length);
    for (const slot of SLOT_DIFFICULTIES) {
      const ctx = context(day, slot, picks);
      const best = (pool: readonly Candidate[], perfectOnly: boolean, current: Best | null): Best | null => {
        let winner = current;
        for (const c of pool) {
          if (taken[c.index]) continue;
          const score = penalty(c, ctx);
          if (perfectOnly && score !== 0) continue;
          if (winner && score > winner.score) continue;
          const h = mix2(daySeed, c.hash);
          if (better(score, h, c.entry.id, winner)) winner = { score, hash: h, candidate: c };
        }
        return winner;
      };
      // A perfect candidate can only have an exact difficulty.
      let winner: Best | null = null;
      for (const d of slot) winner = best(byDifficulty.get(d) ?? [], true, winner);
      // Otherwise the best eligible question; low-quality ones only when nothing eligible scores below them.
      if (!winner) winner = best(eligible, false, null);
      if (!winner || winner.score >= P_LOW_QUALITY) winner = best(ineligible, false, winner);
      if (!winner) break; // bank smaller than five questions
      picks.push(winner.candidate);
      taken[winner.candidate.index] = 1;
    }
    return picks.map((p) => p.entry.id);
  }

  function picksForDay(dayIndex: number): readonly string[] {
    if (!Number.isInteger(dayIndex) || dayIndex < 0) throw new RangeError(`no game on day index ${dayIndex}`);
    while (days.length <= dayIndex) {
      const day = days.length;
      const ids = fixed.get(day) ?? pickDay(day);
      days.push(ids);
      record(day, ids);
    }
    return days[dayIndex];
  }

  return {
    picksForDay,
    picksForDate: (date: string) => picksForDay(dayIndexFor(date)),
  };
}

const schedulers = new WeakMap<ManifestIndex, { overrides: DailyOverrides; scheduler: DailyScheduler }>();

/** The five question ids for a game date (date must be on or after GAME_EPOCH). */
export async function getDailyQuestionIds(date: string): Promise<readonly string[]> {
  const [manifest, overrides] = await Promise.all([getManifest(), getDailyOverrides()]);
  let hit = schedulers.get(manifest);
  if (!hit || hit.overrides !== overrides) {
    hit = { overrides, scheduler: createDailyScheduler(manifest.entries, overrides) };
    schedulers.set(manifest, hit);
  }
  return hit.scheduler.picksForDate(date);
}
