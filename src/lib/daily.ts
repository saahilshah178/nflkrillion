/**
 * Daily question selection.
 *
 * Every server computes the same five questions for a date from the manifest
 * alone (plus the optional overrides file). The schedule is built by walking
 * forward from GAME_EPOCH one day at a time, so constraints that depend on
 * history (no repeats within QUESTION_COOLDOWN_DAYS, families at most about once a week) are
 * enforced identically everywhere. The walk is memoised per process.
 *
 * Each slot takes the candidate with the lowest (penalty, hash(date, id), id).
 * The penalty encodes the rules in priority order, so when the bank is too
 * small to satisfy everything (the fixtures have 8 questions) the selection
 * degrades gracefully instead of failing:
 *
 *   1. no question repeats within QUESTION_COOLDOWN_DAYS (least recent wins if forced)
 *   2. five different families in a day
 *   3. five different family groups in a day (FAMILY_GROUPS: families that feel alike)
 *   4. quality >= DAILY_MIN_QUALITY (higher quality wins if forced)
 *   5. mostly "name a player": at most MAX_OTHER_ANSWER_PLAYS plays (one) ask for another kind of
 *      answer (a coach or a college; every question needs 50+ answers, so there are only a few
 *      and most days are five player plays); MAX_PER_ANSWER_TYPE still caps each kind
 *   6. at least four different categories per day (at most one shared category)
 *   7. groups in GROUP_COOLDOWN_DAYS rest between appearances
 *   8. the opening play is a marquee question (OPENER_MIN_QUALITY, not an excluded group)
 *   9. no family used within FAMILY_COOLDOWN_DAYS
 *  10. the difficulty ramp SLOT_DIFFICULTIES (closest difficulty wins if forced)
 *
 * Stability: the tie-break is a hash of the date and the question id, never an
 * array position, so reordering the manifest or adding questions that are not
 * eligible changes nothing, and adding eligible questions changes a day only
 * if a new question beats that day's pick for a slot. Limit of the guarantee:
 * once one day changes, later days can shift too, because the cooldowns see a
 * different history. To make already-played days immutable across a bank
 * rebuild, freeze them into `data/bank/daily-overrides.json` with
 * `npm run daily:freeze` (overrides always win, and they feed the history).
 * A pinned question that is no longer in the bank leaves a gap: that play is
 * picked again by the rules above, around the day's other pinned plays, which
 * stay where they are (freeze again to write the repaired day).
 */
import { getDailyOverrides, getManifest, type DailyOverrides, type ManifestIndex } from "./bank";
import { dateForDayIndex, dayIndexFor, isStrictDate } from "./dates";
import { PLAYS_PER_DRIVE } from "./game";
import { hashString, mix2 } from "./hash";
import type { ManifestEntry } from "./types";

export const DAILY_MIN_QUALITY = 70;
export const QUESTION_COOLDOWN_DAYS = 80;
export const FAMILY_COOLDOWN_DAYS = 7;
/** The first play of the day sets the tone: only the strongest questions open a drive. */
export const OPENER_MIN_QUALITY = 80;

/**
 * Families that feel alike to a player, even when their categories differ.
 * A day uses each group at most once; a family not listed is its own group.
 */
export const FAMILY_GROUPS: Readonly<Record<string, string>> = {
  "sacked-by": "qb-defense",
  "sacked-qb": "qb-defense",
  "threw-int-to": "qb-defense",
  "intercepted-qb": "qb-defense",
  "pick-six-of-qb": "qb-defense",
  "td-from-qb": "qb-receiver",
  "td-to-receiver": "qb-receiver",
  "td-from-both-qbs": "qb-receiver",
  "played-both": "roster",
  "team-position": "roster",
  "sb-roster": "roster",
  "notable-team-roster": "roster",
  "team-jersey": "roster",
  "position-jersey": "roster",
  "one-team-career": "roster",
  // Careers that moved around: played for / scored for many teams.
  journeyman: "journeys",
  "many-teams": "journeys",
  "scored-for-teams": "journeys",
  "current-players": "current",
  undrafted: "undrafted",
  // Questions about names rather than play ("first name starts with J").
  "name-game": "wordplay",
  "first-overall-picks": "first-round",
  "top-picks": "first-round",
  "team-top10-picks": "first-round",
  "first-round-team": "first-round",
  "first-round-year": "first-round",
  "first-round-position": "first-round",
  "first-round-college": "first-round",
  "college-players": "college",
  "college-position": "college",
  "college-producers": "college",
  "coach-of": "coach",
  "coach-playoffs": "coach",
  "coach-career": "coach",
  "coach-beat-coach-playoffs": "coach",
  "qb-started-for": "qb-games",
  "qb-playoff-start-for": "qb-games",
  "qb-playoffs": "qb-games",
  "qb-beat-qb-playoffs": "qb-games",
  "qb-franchises": "qb-games",
  "qb-thanksgiving": "qb-games",
  "team-season-feat": "team-stats",
  "team-leader": "team-stats",
  "team-td-pass": "team-stats",
  // Team, Super Bowl and coach answers.
  "sb-teams": "super-bowl-history",
  "sb-opponents": "super-bowl-history",
  "sb-games": "super-bowl-history",
  "sb-coaches": "super-bowl-history",
  "player-teams": "roster",
  "qb-playoff-opponents": "playoff-history",
  "team-playoff-opponents": "playoff-history",
  "team-runs": "playoff-history",
  "big-game-opponents": "star-stats",
  "team-had": "stat-marks",
  "team-results": "team-records",
  "season-playoff-teams": "team-records",
  "draft-teams": "draft-facts",
  // Big pools (pipeline families/big_pools.py): hundreds to thousands of answers each.
  "team-roster": "big-roster",
  "division-roster": "big-roster",
  "division-era": "big-roster",
  "conference-era": "big-roster",
  "league-era": "big-roster",
  "position-pool": "big-roster",
  "league-feats": "big-stats",
  "feats-era": "big-stats",
  "first-round-all": "big-draft",
  "draft-round": "big-draft",
  "current-pool": "current",
  "name-pool": "wordplay",
};
/**
 * Groups that would otherwise crowd the schedule (they hold a large share of
 * the eligible bank): days that must pass before the group appears again.
 */
export const GROUP_COOLDOWN_DAYS: Readonly<Record<string, number>> = {
  "qb-defense": 3,
  // Small pools that the answer-type mix would otherwise lean on every day ...
  coach: 3,
  "super-bowl-history": 2,
  // ... and large ones that would otherwise show up most days.
  "playoff-history": 2,
  "star-stats": 2,
  roster: 2,
  // Name games are a change of pace, not the point: at most one every third day.
  wordplay: 2,
  journeys: 1,
  // Many near-identical "played for ..." lists: one every other day at most.
  "big-roster": 1,
};
/**
 * "Name a player" is the heart of the game: four of the five plays ask for a player and one asks
 * for another kind of answer (a team, a Super Bowl, a coach or a college), whichever wins its
 * slot. MAX_PER_ANSWER_TYPE caps each kind (types not listed get DEFAULT_MAX_PER_ANSWER_TYPE);
 * MAX_OTHER_ANSWER_PLAYS caps all the kinds other than PRIMARY_ANSWER_TYPE together. Both rank
 * below the repeat rule, so a bank short of player questions degrades gracefully.
 */
export const PRIMARY_ANSWER_TYPE = "player";
export const MAX_PER_ANSWER_TYPE: Readonly<Record<string, number>> = { player: 4 };
export const DEFAULT_MAX_PER_ANSWER_TYPE = 1;
export const MAX_OTHER_ANSWER_PLAYS = 1;
/** Groups that never open a drive. */
export const OPENER_EXCLUDED_GROUPS: ReadonlySet<string> = new Set(["qb-defense", "wordplay"]);
/** Allowed difficulties per play, easiest first. */
export const SLOT_DIFFICULTIES: readonly (readonly number[])[] = [[1, 2], [1, 2], [2, 3], [3], [3, 4, 5]];

// Penalty tiers. Each tier dominates the sum of every tier below it.
const P_REPEAT = 1e13;
const P_REPEAT_PER_DAY = 1e10;
const P_SAME_FAMILY_TODAY = 1e10 / 2; // still far above all lower tiers combined
const P_SAME_GROUP_TODAY = 1e9;
const P_LOW_QUALITY = 1e8;
const P_LOW_QUALITY_PER_POINT = 1e6;
const P_ANSWER_TYPE_FULL = 1e7 / 2;
const P_CATEGORY = 1e6 / 2;
const P_GROUP_RECENT = 2.5e5;
const P_OPENER = 1e5;
const P_FAMILY_RECENT = 1e4;
const P_FAMILY_RECENT_PER_DAY = 1e3;
const P_DIFFICULTY = 5e3;

interface Candidate {
  entry: ManifestEntry;
  hash: number;
  /** Dense integer keys so the hot loop does no string hashing. */
  index: number;
  family: number;
  group: number;
  category: number;
  type: number;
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

/**
 * Overrides that name five distinct questions, by play. A question that is not in the manifest
 * (removed from the bank since the day was pinned) becomes null: a gap the scheduler fills.
 */
function validOverrides(
  overrides: DailyOverrides,
  byId: ReadonlyMap<string, ManifestEntry>,
): Map<number, (string | null)[]> {
  const out = new Map<number, (string | null)[]>();
  for (const [date, ids] of Object.entries(overrides)) {
    const ok =
      isStrictDate(date) &&
      dayIndexFor(date) >= 0 &&
      Array.isArray(ids) &&
      ids.length === PLAYS_PER_DRIVE &&
      new Set(ids).size === ids.length;
    if (ok) out.set(dayIndexFor(date), ids.map((id) => (byId.has(id) ? id : null)));
    else console.warn(`[daily] ignoring invalid override for ${date}`);
  }
  return out;
}

export function createDailyScheduler(entries: readonly ManifestEntry[], overrides: DailyOverrides = {}): DailyScheduler {
  const byId = new Map<string, ManifestEntry>();
  for (const e of entries) if (!byId.has(e.id)) byId.set(e.id, e);
  const familyIds = new Map<string, number>();
  const groupIds = new Map<string, number>();
  const categoryIds = new Map<string, number>();
  const typeIds = new Map<string, number>();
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
    group: dense(groupIds, FAMILY_GROUPS[entry.family] ?? entry.family),
    category: dense(categoryIds, entry.category),
    type: dense(typeIds, entry.entityType),
  }));
  const candidateById = new Map(candidates.map((c) => [c.entry.id, c]));
  const primaryType = typeIds.get(PRIMARY_ANSWER_TYPE) ?? -1;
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
  const lastGroupDay = new Int32Array(groupIds.size).fill(NEVER);
  const groupCooldown = new Int32Array(groupIds.size);
  const openerExcluded = new Uint8Array(groupIds.size);
  const typeLimit = new Int32Array(typeIds.size);
  for (const [name, id] of typeIds) typeLimit[id] = MAX_PER_ANSWER_TYPE[name] ?? DEFAULT_MAX_PER_ANSWER_TYPE;
  for (const [name, id] of groupIds) {
    groupCooldown[id] = GROUP_COOLDOWN_DAYS[name] ?? 0;
    if (OPENER_EXCLUDED_GROUPS.has(name)) openerExcluded[id] = 1;
  }

  function record(day: number, ids: readonly string[]) {
    for (const id of ids) {
      const c = candidateById.get(id);
      if (!c) continue;
      lastQuestionDay[c.index] = day;
      lastFamilyDay[c.family] = day;
      lastGroupDay[c.group] = day;
    }
  }

  /** What the picks made so far today imply for the next slot; computed once per slot. */
  interface DayContext {
    day: number;
    slot: readonly number[];
    /** True for the first play of the day. */
    opener: boolean;
    families: Uint8Array;
    groups: Uint8Array;
    categories: Uint8Array;
    /** Plays so far per answer type. */
    types: Uint8Array;
    /** Plays so far that ask for something other than PRIMARY_ANSWER_TYPE. */
    others: number;
    /** Two picks already share a category. */
    hasSharedCategory: boolean;
  }

  function context(day: number, slot: readonly number[], picks: readonly Candidate[], opener: boolean): DayContext {
    const families = new Uint8Array(familyIds.size);
    const groups = new Uint8Array(groupIds.size);
    const categories = new Uint8Array(categoryIds.size);
    const types = new Uint8Array(typeIds.size);
    let distinct = 0;
    let others = 0;
    for (const q of picks) {
      if (q.type !== primaryType) others++;
      families[q.family] = 1;
      groups[q.group] = 1;
      if (!categories[q.category]) distinct++;
      categories[q.category] = 1;
      types[q.type]++;
    }
    return {
      day,
      slot,
      opener,
      families,
      groups,
      categories,
      types,
      others,
      hasSharedCategory: distinct < picks.length,
    };
  }

  function penalty(c: Candidate, ctx: DayContext): number {
    const e = c.entry;
    let p = 0;
    const sinceQ = ctx.day - lastQuestionDay[c.index];
    if (sinceQ < QUESTION_COOLDOWN_DAYS) p += P_REPEAT + (QUESTION_COOLDOWN_DAYS - sinceQ) * P_REPEAT_PER_DAY;
    if (ctx.families[c.family]) p += P_SAME_FAMILY_TODAY;
    else if (ctx.groups[c.group]) p += P_SAME_GROUP_TODAY;
    if (e.quality < DAILY_MIN_QUALITY) p += P_LOW_QUALITY + (DAILY_MIN_QUALITY - e.quality) * P_LOW_QUALITY_PER_POINT;
    if (ctx.types[c.type] >= typeLimit[c.type]) p += P_ANSWER_TYPE_FULL;
    else if (c.type !== primaryType && ctx.others >= MAX_OTHER_ANSWER_PLAYS) p += P_ANSWER_TYPE_FULL;
    // A day may share one category between two plays (>= 4 distinct of 5), not more.
    if (ctx.hasSharedCategory && ctx.categories[c.category]) p += P_CATEGORY;
    if (ctx.day - lastGroupDay[c.group] < groupCooldown[c.group]) p += P_GROUP_RECENT;
    if (ctx.opener && (e.quality < OPENER_MIN_QUALITY || openerExcluded[c.group])) p += P_OPENER;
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

  /** The day's five picks. `pinned` (a repaired override) fixes some plays; the rest are chosen around them. */
  function pickDay(day: number, pinned: readonly (string | null)[] = []): string[] {
    const daySeed = hashString(`go-long:daily:${dateForDayIndex(day)}`);
    const fixedAt = SLOT_DIFFICULTIES.map((_, i) => {
      const id = pinned[i];
      return id ? (candidateById.get(id) ?? null) : null;
    });
    const picks: Candidate[] = [];
    const taken = new Uint8Array(candidates.length);
    for (const c of fixedAt) if (c) taken[c.index] = 1;
    for (let i = 0; i < SLOT_DIFFICULTIES.length; i++) {
      const slot = SLOT_DIFFICULTIES[i];
      const fixedPick = fixedAt[i];
      if (fixedPick) {
        picks.push(fixedPick);
        continue;
      }
      // Pinned plays later in the day count as already part of it (families, groups, answer types).
      const later = fixedAt.slice(i + 1).filter((c): c is Candidate => c !== null);
      const ctx = context(day, slot, [...picks, ...later], i === 0);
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
      if (!winner) continue; // bank smaller than five questions
      picks.push(winner.candidate);
      taken[winner.candidate.index] = 1;
    }
    return picks.map((p) => p.entry.id);
  }

  function picksForDay(dayIndex: number): readonly string[] {
    if (!Number.isInteger(dayIndex) || dayIndex < 0) throw new RangeError(`no game on day index ${dayIndex}`);
    while (days.length <= dayIndex) {
      const day = days.length;
      const pinned = fixed.get(day);
      const ids = pinned && pinned.every((id) => id !== null) ? (pinned as string[]) : pickDay(day, pinned);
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
