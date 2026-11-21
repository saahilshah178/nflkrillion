/**
 * Shared contracts for Go Long.
 *
 * This file is the single source of truth for every shape that crosses a
 * boundary: pipeline -> data files, data files -> server, server -> browser.
 * The Python pipeline (pipeline/nflq) writes JSON that must match the "data
 * file" types below exactly.
 */

// ---------------------------------------------------------------------------
// Entities
// ---------------------------------------------------------------------------

export type EntityType = "player" | "team" | "coach" | "college";

/**
 * Stable entity id (stable across pipeline rebuilds; answer counts are keyed by it).
 *  - player:  nflverse gsis_id with the "00-00" prefix and leading zeros removed
 *             ("00-0019596" -> "19596"); legacy non-numeric ids are kept as-is ("BRA301078");
 *             curated pre-1974 legends use "x-<slug>".
 *  - team:    current franchise abbreviation ("NE", "LV", "LA", "LAC", ...)
 *  - coach:   slug of the full name ("bill-belichick")
 *  - college: slug of the canonical school name ("ohio-state")
 */
export type EntityId = string;

/** data/universe/players.json */
export interface PlayerUniverseFile {
  version: string;
  /** Column order of each row. */
  cols: ["id", "name", "pos", "from", "to", "fame", "alt"];
  /**
   * [id, display name, position, first season, last season, fame 0-99, alternate names]
   * `fame` only orders search suggestions. `alt` holds nicknames / former names
   * that should also match in search ("Megatron", "Chad Ochocinco"); may be [].
   * A `from` of 1974 means "1974 or earlier" for nflverse-sourced players.
   */
  rows: [EntityId, string, string, number, number, number, string[]][];
}

/** data/universe/{teams,coaches,colleges}.json */
export interface SimpleUniverseFile {
  version: string;
  cols: ["id", "name", "sub", "fame", "alt"];
  /**
   * [id, display name, subtitle shown in suggestions, fame 0-99, alternate names]
   * e.g. ["NE", "New England Patriots", "AFC East", 80, ["Pats", "Boston Patriots"]]
   *      ["bill-belichick", "Bill Belichick", "Head coach 1991-2023", 95, []]
   */
  rows: [EntityId, string, string, number, string[]][];
}

// ---------------------------------------------------------------------------
// Question bank (data/bank)
// ---------------------------------------------------------------------------

export type Category =
  | "draft" // draft position, class, college-to-pro
  | "stats" // season / game / career statistical feats
  | "teams" // who played for / wore a number for a team
  | "connections" // player-to-player links (caught a TD from X, intercepted Y)
  | "college" // where players went to school
  | "awards" // MVPs, Hall of Fame, All-Pro, Super Bowl honors
  | "games" // starters, playoff and Super Bowl participants, results
  | "coaches"; // head coaches

/**
 * One accepted answer: [entity id, prior, detail].
 *  - prior:  predicted share of players who would give this answer when nobody
 *            has played yet, in parts per million within the question
 *            (all priors of a question sum to ~1_000_000, each >= 1).
 *            Derived from web-obscurity signals; see README "Grading".
 *  - detail: short fact that proves the answer is right, shown after answering
 *            ("1,964 yds in 2012", "2011-2014", "Pick 199 in 2000"). "" if none.
 */
export type BankAnswer = [id: EntityId, prior: number, detail: string];

export interface BankQuestion {
  /** Stable slug, unique across the bank: "td-from-qb:19596". Never reuse for a different question. */
  id: string;
  /** Imperative prompt: "Name a player who caught a touchdown pass from Tom Brady." */
  prompt: string;
  /** Scope clarification shown under the prompt: "Regular season and playoffs, 2000-2022". "" if none. */
  note: string;
  /** Generator family key: "td-from-qb". */
  family: string;
  category: Category;
  entityType: EntityType;
  /** 1 (any fan can answer) .. 5 (experts only). */
  difficulty: 1 | 2 | 3 | 4 | 5;
  /** 0..100. Daily games only draw from high-quality questions. */
  quality: number;
  /** Sorted by prior, descending. */
  answers: BankAnswer[];
}

/** data/bank/shards/<n>.json */
export interface BankShardFile {
  questions: BankQuestion[];
}

/** One row of the manifest: everything needed to pick questions without loading shards. */
export interface ManifestEntry {
  id: string;
  shard: number;
  family: string;
  category: Category;
  entityType: EntityType;
  difficulty: 1 | 2 | 3 | 4 | 5;
  quality: number;
  /** Number of accepted answers. */
  n: number;
}

/** data/bank/manifest.json */
export interface BankManifestFile {
  version: string;
  generatedAt: string;
  shardCount: number;
  questions: ManifestEntry[];
}

// ---------------------------------------------------------------------------
// HTTP API (server -> browser). Nothing here may leak answers before the
// player has committed to one.
// ---------------------------------------------------------------------------

/** A question as the browser sees it before answering. */
export interface PlayPrompt {
  id: string;
  prompt: string;
  note: string;
  category: Category;
  entityType: EntityType;
  difficulty: 1 | 2 | 3 | 4 | 5;
}

/** GET /api/daily[?date=YYYY-MM-DD][&playerId=...] */
export interface DailyResponse {
  /** Game day in America/New_York, YYYY-MM-DD. */
  date: string;
  /** 1-based game number (day 1 = GAME_EPOCH). */
  number: number;
  plays: PlayPrompt[];
  clockSeconds: number;
  /**
   * Results this player already has for this date, by play index (null = not
   * yet answered). Lets a refresh or a second device resume. Empty when no
   * playerId was sent.
   */
  progress: (AnswerResult | null)[];
  summary: DriveSummary | null;
}

/** GET /api/practice[?exclude=id,id][&category=...] */
export interface PracticeResponse {
  play: PlayPrompt;
  clockSeconds: number;
}

/** POST /api/answer */
export interface AnswerRequest {
  questionId: string;
  /** Chosen entity, or null when the clock ran out / the player passed. */
  entityId: EntityId | null;
  /** Why entityId is null. */
  outcome?: "timeout" | "pass";
  mode: "daily" | "practice";
  /** Required for mode "daily". */
  date?: string;
  /** Anonymous, browser-generated UUID. */
  playerId: string;
}

export type TierKey =
  | "incomplete" // wrong answer, pass or timeout: 0 yards
  | "sneak" // 1-3
  | "checkdown" // 4-7
  | "first-down" // 8-11
  | "chunk" // 12-15
  | "deep-shot" // 16-19
  | "bomb"; // 20

export interface RevealAnswer {
  id: EntityId;
  name: string;
  detail: string;
  /** Share of players who gave this answer, 0..1. */
  share: number;
  yards: number;
}

export interface AnswerResult {
  questionId: string;
  valid: boolean;
  outcome: "answered" | "timeout" | "pass";
  yards: number;
  tier: TierKey;
  /** The entity the player chose (null on timeout / pass). `detail` is "" when invalid. */
  answer: { id: EntityId; name: string; detail: string } | null;
  /** Share of players who gave this answer before this player did, 0..1 (0 when invalid). */
  share: number;
  /** Share of players whose answer was strictly more common than this one, 0..1. Drives yards. */
  rarity: number;
  /** How many real answers this question had been graded against. 0 = web-obscurity estimate only. */
  sampleSize: number;
  reveal: {
    /** Number of accepted answers. */
    totalAnswers: number;
    /** Most common answers, up to 5. */
    top: RevealAnswer[];
    /** A few of the rarest accepted answers, up to 3. */
    deepCuts: RevealAnswer[];
  };
}

export interface AnswerResponse {
  result: AnswerResult;
  /** Present for mode "daily". */
  daily?: {
    playIndex: number;
    totalYards: number;
    done: boolean;
    summary: DriveSummary | null;
  };
}

export type DriveResultKey =
  | "three-and-out" // 0-24
  | "punt" // 25-49
  | "midfield" // 50-64
  | "field-goal" // 65-79
  | "red-zone" // 80-99
  | "touchdown"; // 100

export interface DriveSummary {
  date: string;
  number: number;
  totalYards: number;
  result: DriveResultKey;
  /** Players who have finished this date's game (including this one). */
  players: number;
  /** Share of finished players this player out-gained, 0..1; null until enough players exist. */
  beatPct: number | null;
  /** Mean total yards of finished players; null until enough players exist. */
  averageYards: number | null;
}

/** GET /api/stats?date=YYYY-MM-DD */
export interface DayStatsResponse {
  date: string;
  number: number;
  players: number;
  averageYards: number | null;
  /** 21 buckets of 5 yards: [0-4, 5-9, ..., 95-99, 100]. */
  histogram: number[];
}

export interface ApiError {
  error: string;
}
