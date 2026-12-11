/**
 * Grading: pure functions implementing README "How a play is graded".
 *
 *   share(a)  = (count(a) + K * prior(a)) / (N + K)        prior = ppm / 1e6, K = PRIOR_STRENGTH
 *   rarity(a) = sum of share(b) over answers b strictly more common than a
 *   yards     = yardsForRarity(rarity)                     0 for wrong answers, passes and timeouts
 *
 * Comparisons use the exact integer weight `count * 1e6 + K * priorPpm`, so ties
 * are exact and never depend on floating-point rounding. N is the number of
 * counted correct answers, i.e. the sum of counts over ids in the answer set;
 * counts for ids outside the answer set are ignored.
 *
 * No I/O here: entity names and fame are passed in by the caller.
 */
import { HAIL_MARY_YARDS, PRIOR_STRENGTH, tierForYards, yardsForRarity } from "./game";
import type { AnswerListEntry, AnswerResult, BankAnswer, BankQuestion, EntityId, RevealAnswer } from "./types";

const PPM = 1_000_000;
export const REVEAL_TOP = 5;
export const REVEAL_DEEP_CUTS = 3;

/** Raw stored counts for one question: entity id -> number of players who gave it. */
export type AnswerCounts = Readonly<Record<string, number>>;

export interface StandingEntry {
  id: EntityId;
  detail: string;
  /** Position in the bank's answer list (sorted by prior, descending). Stable tie-breaker. */
  index: number;
  priorPpm: number;
  count: number;
  /** count * 1e6 + K * priorPpm. Exact integer; larger = more common. */
  weight: number;
  share: number;
  rarity: number;
  yards: number;
}

export interface Standing {
  /** N: counted correct answers so far. */
  sampleSize: number;
  /** All accepted answers in bank order. */
  entries: StandingEntry[];
  byId: ReadonlyMap<EntityId, StandingEntry>;
}

function cleanCount(value: unknown): number {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

function cleanPrior(value: unknown): number {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) && n > 0 ? Math.round(n) : 0;
}

/** Share, rarity and yards for every accepted answer of a question, given counts so far. */
export function computeStanding(answers: readonly BankAnswer[], counts: AnswerCounts): Standing {
  const entries: StandingEntry[] = [];
  const byId = new Map<EntityId, StandingEntry>();
  let sampleSize = 0;

  answers.forEach(([id, prior, detail], index) => {
    if (byId.has(id)) return; // defensive: a duplicate id must not be counted twice
    const count = Object.prototype.hasOwnProperty.call(counts, id) ? cleanCount(counts[id]) : 0;
    const priorPpm = cleanPrior(prior);
    sampleSize += count;
    const entry: StandingEntry = {
      id,
      detail: detail ?? "",
      index,
      priorPpm,
      count,
      weight: count * PPM + PRIOR_STRENGTH * priorPpm,
      share: 0,
      rarity: 0,
      yards: 0,
    };
    entries.push(entry);
    byId.set(id, entry);
  });

  const denominator = (sampleSize + PRIOR_STRENGTH) * PPM;
  const byWeight = [...entries].sort((a, b) => b.weight - a.weight);
  let moreCommonWeight = 0; // sum of weights strictly greater than the current group
  for (let i = 0; i < byWeight.length; ) {
    const w = byWeight[i].weight;
    let j = i;
    let groupWeight = 0;
    while (j < byWeight.length && byWeight[j].weight === w) {
      const e = byWeight[j];
      e.share = e.weight / denominator;
      e.rarity = moreCommonWeight / denominator;
      e.yards = yardsForRarity(e.rarity);
      groupWeight += e.weight;
      j++;
    }
    moreCommonWeight += groupWeight;
    i = j;
  }

  return { sampleSize, entries, byId };
}

/** Most common first; exact ties broken by prior, then bank order. */
function compareCommonFirst(a: StandingEntry, b: StandingEntry): number {
  return b.weight - a.weight || b.priorPpm - a.priorPpm || a.index - b.index;
}

export function selectTop(standing: Standing, limit = REVEAL_TOP): StandingEntry[] {
  return [...standing.entries].sort(compareCommonFirst).slice(0, limit);
}

/**
 * Up to `limit` rare accepted answers for the reveal. Deterministic, but not
 * simply the bottom three: from a pool of the rarest answers (outside the top),
 * prefer answers with a detail line, then the rarest yardage band, and among
 * answers worth the same yards the most recognisable (universe fame).
 */
export function selectDeepCuts(
  standing: Standing,
  fameOf: (id: EntityId) => number,
  exclude: ReadonlySet<EntityId>,
  limit = REVEAL_DEEP_CUTS,
): StandingEntry[] {
  const rest = standing.entries.filter((e) => !exclude.has(e.id));
  if (rest.length === 0 || limit <= 0) return [];
  const rarestFirst = [...rest].sort((a, b) => compareCommonFirst(b, a));
  const poolSize = Math.min(rarestFirst.length, Math.max(limit * 3, Math.ceil(rarestFirst.length * 0.15)));
  const pool = rarestFirst.slice(0, poolSize).map((e) => ({ e, fame: fameOf(e.id), hasDetail: e.detail !== "" }));
  pool.sort(
    (a, b) =>
      Number(b.hasDetail) - Number(a.hasDetail) ||
      b.e.yards - a.e.yards ||
      b.fame - a.fame ||
      a.e.weight - b.e.weight ||
      a.e.index - b.e.index,
  );
  return pool.slice(0, limit).map((p) => p.e);
}

export interface EntityLookup {
  /** Display name, or undefined when the id is not in the universe. */
  nameOf(id: EntityId): string | undefined;
  /** Universe fame 0-99 (0 when unknown). */
  fameOf(id: EntityId): number;
}

function toReveal(e: StandingEntry, lookup: EntityLookup): RevealAnswer {
  return { id: e.id, name: lookup.nameOf(e.id) ?? e.id, detail: e.detail, share: e.share, yards: e.yards };
}

export function buildReveal(standing: Standing, lookup: EntityLookup): AnswerResult["reveal"] {
  const top = selectTop(standing);
  const deepCuts = selectDeepCuts(standing, (id) => lookup.fameOf(id), new Set(top.map((e) => e.id)));
  return {
    totalAnswers: standing.entries.length,
    top: top.map((e) => toReveal(e, lookup)),
    deepCuts: deepCuts.map((e) => toReveal(e, lookup)),
  };
}

/**
 * Every accepted answer, most common first (ties: prior, then bank order), each with its share,
 * the yards it is worth now and the tier those yards fall in. The Hail Mary is listed with its
 * ordinary yards; the caller says separately which answer it is.
 */
export function buildAnswerList(standing: Standing, lookup: EntityLookup): AnswerListEntry[] {
  return [...standing.entries]
    .sort(compareCommonFirst)
    .map((e) => [e.id, lookup.nameOf(e.id) ?? e.id, e.detail, e.share, e.yards, tierForYards(e.yards).key]);
}

export interface GradeInput {
  question: Pick<BankQuestion, "id" | "answers" | "hailMary">;
  /** Counts before this player's answer is added. */
  counts: AnswerCounts;
  entityId: EntityId | null;
  /** Why entityId is null. Ignored when an entity was chosen. */
  outcome?: "timeout" | "pass";
  lookup: EntityLookup;
}

/** Whether an entity id is an accepted answer of a question. */
export function isAccepted(question: Pick<BankQuestion, "answers">, entityId: EntityId | null): boolean {
  if (entityId === null) return false;
  return question.answers.some(([id]) => id === entityId);
}

/** Whether an entity is the question's Hail Mary (it must also be an accepted answer). */
export function isHailMary(question: Pick<BankQuestion, "answers" | "hailMary">, entityId: EntityId | null): boolean {
  return entityId !== null && !!question.hailMary && question.hailMary === entityId && isAccepted(question, entityId);
}

/**
 * Grade one play against the counts so far. Pure. The Hail Mary gains HAIL_MARY_YARDS whatever
 * its rarity; it is counted like any other answer, and the reveal does not say which answer it is.
 */
export function gradeAnswer(input: GradeInput): AnswerResult {
  const { question, counts, entityId, lookup } = input;
  const standing = computeStanding(question.answers, counts);
  const reveal = buildReveal(standing, lookup);
  const base = { questionId: question.id, sampleSize: standing.sampleSize, reveal };

  if (entityId === null) {
    const outcome = input.outcome === "timeout" ? "timeout" : "pass";
    return { ...base, valid: false, outcome, yards: 0, tier: "incomplete", answer: null, share: 0, rarity: 0 };
  }

  const entry = standing.byId.get(entityId);
  const name = lookup.nameOf(entityId) ?? entityId;
  if (!entry) {
    return {
      ...base,
      valid: false,
      outcome: "answered",
      yards: 0,
      tier: "incomplete",
      answer: { id: entityId, name, detail: "" },
      share: 0,
      rarity: 0,
    };
  }
  if (isHailMary(question, entityId)) {
    return {
      ...base,
      valid: true,
      outcome: "answered",
      yards: HAIL_MARY_YARDS,
      tier: "hail-mary",
      answer: { id: entityId, name, detail: entry.detail },
      share: entry.share,
      rarity: entry.rarity,
      hailMary: true,
    };
  }
  return {
    ...base,
    valid: true,
    outcome: "answered",
    yards: entry.yards,
    tier: tierForYards(entry.yards).key,
    answer: { id: entityId, name, detail: entry.detail },
    share: entry.share,
    rarity: entry.rarity,
  };
}
