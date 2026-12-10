/**
 * Game rules shared by the server and the browser. Pure constants and pure
 * functions only: no I/O, no Node or DOM APIs.
 */
import type { DriveResultKey, TierKey } from "./types";

export const GAME_NAME = "Go Long";
export const GAME_TAGLINE = "The daily NFL trivia drive where the rarest answer gains the most yards.";

/** First game day (America/New_York). Game number 1. */
export const GAME_EPOCH = "2026-11-21";
export const GAME_TIME_ZONE = "America/New_York";

/** Five plays, up to twenty yards each. */
export const PLAYS_PER_DRIVE = 5;
export const MAX_YARDS_PER_PLAY = 20;
/** The drive starts on your own 20-yard line, like a drive after a touchback. */
export const DRIVE_START_YARD = 20;
/**
 * Yards to the end zone from there. A touchdown takes this many combined over
 * the five plays (an average of 16 a play), not five perfect answers.
 */
export const TOUCHDOWN_YARDS = 100 - DRIVE_START_YARD;

/**
 * Hail Mary: a question with HAIL_MARY_MIN_ANSWERS or more accepted answers hides one secret
 * answer (chosen by the pipeline, at most one per question). Naming it is a touchdown pass: the
 * play gains HAIL_MARY_YARDS, the whole field from the drive's own 20, instead of 1-20.
 */
export const HAIL_MARY_MIN_ANSWERS = 1000;
export const HAIL_MARY_YARDS = TOUCHDOWN_YARDS;
/**
 * The most yards five plays can gain: five Hail Marys. Without one a drive gains at most
 * PLAYS_PER_DRIVE * MAX_YARDS_PER_PLAY (100). Day statistics keep totals up to this.
 */
export const MAX_DRIVE_YARDS = PLAYS_PER_DRIVE * HAIL_MARY_YARDS;

/** Play clock per question, in seconds. */
export const PLAY_CLOCK_SECONDS = 40;

/**
 * Prior strength: how many "virtual players" the web-obscurity estimate is
 * worth. With N real answers on a question, real data carries N / (N + K) of
 * the weight.
 */
export const PRIOR_STRENGTH = 100;

/**
 * Yards for a correct answer. `rarity` is the share of players whose answer
 * was strictly more common (0 = you gave the most common answer, ~1 = almost
 * nobody goes this deep). Any correct answer gains at least a yard.
 */
export function yardsForRarity(rarity: number): number {
  const r = Math.min(1, Math.max(0, rarity));
  return 1 + Math.round((MAX_YARDS_PER_PLAY - 1) * r);
}

export interface TierInfo {
  key: TierKey;
  label: string;
  minYards: number;
  maxYards: number;
  /** One-line flavor shown with the result. */
  blurb: string;
  /** Emoji square used in the share card. */
  emoji: string;
}

export const TIERS: TierInfo[] = [
  { key: "incomplete", label: "Incomplete", minYards: 0, maxYards: 0, blurb: "No gain on the play.", emoji: "⬛" },
  { key: "sneak", label: "QB Sneak", minYards: 1, maxYards: 3, blurb: "Everybody saw that one coming.", emoji: "🟥" },
  { key: "checkdown", label: "Checkdown", minYards: 4, maxYards: 7, blurb: "Safe, popular, short of the sticks.", emoji: "🟧" },
  { key: "first-down", label: "First Down", minYards: 8, maxYards: 11, blurb: "Solid call. Moves the chains.", emoji: "🟨" },
  { key: "chunk", label: "Chunk Play", minYards: 12, maxYards: 15, blurb: "Most players never went there.", emoji: "🟩" },
  { key: "deep-shot", label: "Deep Shot", minYards: 16, maxYards: 19, blurb: "A genuinely rare pull.", emoji: "🟦" },
  { key: "bomb", label: "Bomb", minYards: 20, maxYards: 20, blurb: "Almost nobody goes this deep.", emoji: "🟪" },
  {
    key: "hail-mary",
    label: "Hail Mary",
    minYards: HAIL_MARY_YARDS,
    maxYards: HAIL_MARY_YARDS,
    blurb: "You found the secret answer. Touchdown.",
    emoji: "🏈",
  },
];

export function tierForYards(yards: number): TierInfo {
  for (const tier of TIERS) {
    if (yards >= tier.minYards && yards <= tier.maxYards) return tier;
  }
  return yards > MAX_YARDS_PER_PLAY ? tierInfo(yards >= HAIL_MARY_YARDS ? "hail-mary" : "bomb") : TIERS[0];
}

export function tierInfo(key: TierKey): TierInfo {
  return TIERS.find((t) => t.key === key) ?? TIERS[0];
}

export interface DriveResultInfo {
  key: DriveResultKey;
  label: string;
  minYards: number;
  blurb: string;
}

/**
 * How a drive ends, by total yards gained. The drive starts on your own 20, so
 * each result is where the ball ends up: short of a first down (under 10
 * yards), short of midfield (own 30 to own 49), past midfield (the 50 to the
 * opponent's 36), in field-goal range (their 35 to their 21), in the red zone
 * (their 20 or closer), or in the end zone (TOUCHDOWN_YARDS or more).
 */
export const DRIVE_RESULTS: DriveResultInfo[] = [
  { key: "three-and-out", label: "Three and Out", minYards: 0, blurb: "Bring on the punt team." },
  { key: "punt", label: "Punt", minYards: 10, blurb: "Moved the chains, then stalled." },
  { key: "midfield", label: "Crossed Midfield", minYards: 50 - DRIVE_START_YARD, blurb: "Into opposing territory." },
  { key: "field-goal", label: "Field Goal", minYards: 65 - DRIVE_START_YARD, blurb: "Points on the board." },
  { key: "red-zone", label: "Red Zone", minYards: 80 - DRIVE_START_YARD, blurb: "So close you could taste it." },
  { key: "touchdown", label: "Touchdown", minYards: TOUCHDOWN_YARDS, blurb: "Eighty yards and into the end zone." },
];

export function driveResultForYards(totalYards: number): DriveResultInfo {
  let result = DRIVE_RESULTS[0];
  for (const r of DRIVE_RESULTS) if (totalYards >= r.minYards) result = r;
  return result;
}

/** The yard line (0 = your goal line, 100 = theirs) a drive that has gained `yards` is on. */
export function fieldSpot(yards: number): number {
  return Math.min(100, DRIVE_START_YARD + Math.max(0, Math.round(yards)));
}

/** "Own 20", "Own 35", "Midfield", "Opp 22", "End zone" for a drive that has gained `yards`. */
export function fieldPosition(yards: number): string {
  const spot = fieldSpot(yards);
  if (spot >= 100) return "End zone";
  if (spot === 50) return "Midfield";
  return spot < 50 ? `Own ${spot}` : `Opp ${100 - spot}`;
}

/** Game day (YYYY-MM-DD) in the game's time zone for a given instant. */
export function gameDateFor(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: GAME_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

/** 1-based game number for a game day; values < 1 are before launch. */
export function gameNumberFor(date: string): number {
  const ms = Date.parse(`${date}T00:00:00Z`) - Date.parse(`${GAME_EPOCH}T00:00:00Z`);
  return Math.round(ms / 86_400_000) + 1;
}

export function isValidGameDate(date: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(date) && !Number.isNaN(Date.parse(`${date}T00:00:00Z`));
}
