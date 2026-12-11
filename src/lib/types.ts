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

export type EntityType = "player" | "team" | "coach" | "college" | "superbowl";

/**
 * Stable entity id (stable across pipeline rebuilds; answer counts are keyed by it).
 *  - player:    nflverse gsis_id with the "00-00" prefix and leading zeros removed
 *               ("00-0019596" -> "19596"); legacy non-numeric ids are kept as-is ("BRA301078");
 *               curated pre-1974 legends use "x-<slug>".
 *  - team:      current franchise abbreviation ("NE", "LV", "LA", "LAC", ...)
 *  - coach:     slug of the full name ("bill-belichick")
 *  - college:   slug of the canonical school name ("ohio-state")
 *  - superbowl: "sb-<number>" ("sb-51" is Super Bowl LI)
 */
export type EntityId = string;

/** data/universe/players.json */
export interface PlayerUniverseFile {
  version: string;
  /** Column order of each row. */
  cols: ["id", "name", "pos", "from", "to", "fame", "alt"];
  /**
   * [id, display name, position, first season, last season, fame 0-99, alternate names]
   * `fame` only decides which entity typed text means when several match. `alt`
   * holds nicknames / former names that also count as the name ("Megatron",
   * "Chad Ochocinco"); may be [].
   * A `from` of 1974 means "1974 or earlier" for nflverse-sourced players.
   */
  rows: [EntityId, string, string, number, number, number, string[]][];
}

/** data/universe/{teams,coaches,colleges,superbowls}.json */
export interface SimpleUniverseFile {
  version: string;
  cols: ["id", "name", "sub", "fame", "alt"];
  /**
   * [id, display name, subtitle shown with a locked-in answer, fame 0-99, alternate names]
   * e.g. ["NE", "New England Patriots", "AFC East", 80, ["Pats", "Boston Patriots"]]
   *      ["bill-belichick", "Bill Belichick", "Head coach 1991-2023", 95, []]
   *      ["sb-51", "Super Bowl LI", "Feb 5, 2017 · Patriots 34, Falcons 28", 70, ["Super Bowl 51", "2017 Super Bowl"]]
   * Super Bowls are named by exact number only (see client/search-core.ts): the name and
   * every alternate name contribute their non-filler words as keys.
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
  | "coaches" // head coaches
  | "superbowl" // the Super Bowls themselves: who played, where, how they ended
  | "careers" // career shapes: many teams, long careers, undrafted
  | "names"; // name games: first letters, last names that are colors or presidents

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
  /**
   * The question's one Hail Mary: a secret accepted answer worth HAIL_MARY_YARDS (a touchdown)
   * instead of the usual 1-20. Only questions with HAIL_MARY_MIN_ANSWERS (1,000) or more answers
   * have one; null (or absent, in hand-written fixtures) otherwise. Never sent to the browser.
   */
  hailMary?: EntityId | null;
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
// HTTP API (server -> browser). Before the player has committed to an answer
// the browser gets no answer list, no priors (how common each answer is) and
// no details. It does get a membership filter (`PlayPrompt.accept`), so the
// answer box can shake at once when a submitted name does not fit: a player
// can find out whether a given name fits by submitting it, but not which
// answers are rare.
// ---------------------------------------------------------------------------

/** A question as the browser sees it before answering. */
export interface PlayPrompt {
  id: string;
  prompt: string;
  note: string;
  category: Category;
  entityType: EntityType;
  difficulty: 1 | 2 | 3 | 4 | 5;
  /**
   * Which entities fit the question, as salted hashes of the accepted answer
   * ids: base64 of a little-endian Uint32Array of sorted, distinct
   * `answerKey(question id, entity id)` values (see lib/accept.ts). Collisions
   * are possible but rare; POST /api/answer has the final say.
   */
  accept: string;
  /** The question has a Hail Mary: one secret answer that scores a touchdown. Which one is not said. */
  hailMary: boolean;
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
   * playerId was sent. A result whose questionId differs from the play's id was
   * given to a question that has since been replaced in that spot.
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
  /**
   * Chosen entity, or null when the clock ran out / the player passed. An entity
   * that is not an accepted answer is refused with a NotApplicableError (HTTP 422)
   * and the play stays open.
   */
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
  | "bomb" // 20
  | "hail-mary"; // the question's one secret answer: HAIL_MARY_YARDS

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
  /**
   * True for an accepted answer. False for a pass or a timeout, and for wrong
   * answers stored before wrong answers stopped being accepted (those have
   * outcome "answered" and 0 yards; they can still come back as progress).
   */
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
  /** True when the answer was the question's Hail Mary (yards are then HAIL_MARY_YARDS). */
  hailMary?: boolean;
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

/** One accepted answer in the full list: [id, name, detail, share 0..1, yards, tier]. */
export type AnswerListEntry = [id: EntityId, name: string, detail: string, share: number, yards: number, tier: TierKey];

/**
 * GET /api/answers?questionId=...&date=YYYY-MM-DD&playerId=...
 * Every accepted answer of one of the day's plays, graded against everyone's answers so far.
 * Only served to a player who has finished that day's drive (HTTP 403 before).
 */
export interface AnswerListResponse {
  questionId: string;
  /** Correct answers counted so far (0 = the web-obscurity estimate alone). */
  sampleSize: number;
  /** Every accepted answer, most common first. `tier` is the tier its yards fall in. */
  answers: AnswerListEntry[];
  /** The question's Hail Mary, revealed once the drive is over (it is also in `answers`); null when none. */
  hailMary: EntityId | null;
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

/** By total yards gained from the own 20 (lib/game.ts, DRIVE_RESULTS). */
export type DriveResultKey =
  | "three-and-out" // 0-9
  | "punt" // 10-29
  | "midfield" // 30-44
  | "field-goal" // 45-59
  | "red-zone" // 60-79
  | "touchdown"; // 80 or more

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
  /** 21 buckets of 5 yards: [0-4, 5-9, ..., 95-99, 100 or more]. */
  histogram: number[];
}

export interface ApiError {
  error: string;
  /** Machine-readable reason, when the client handles the error specially. */
  code?: "not-applicable";
}

/**
 * POST /api/answer, HTTP 422: the chosen entity is not an accepted answer.
 * Nothing was stored and the play is still open, so the player can answer again.
 */
export interface NotApplicableError extends ApiError {
  code: "not-applicable";
  /** The entity as the question's universe names it; null when the id is not in that universe. */
  entity: { id: EntityId; name: string } | null;
}
