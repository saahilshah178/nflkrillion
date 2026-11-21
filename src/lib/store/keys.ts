/**
 * Redis key schema (all keys share one prefix so the namespace can be bumped).
 *
 *   gl:v1:q:{questionId}:c          hash  entityId -> correct answers counted
 *   gl:v1:q:{questionId}:w          hash  entityId -> wrong answers counted (analysis only)
 *   gl:v1:p:{playerId}:seen         hash  questionId -> 1; one counted answer per player and question
 *   gl:v1:d:{date}:p:{playerId}     hash  "0".."4" -> AnswerResult JSON ("P:<ms>" while being graded),
 *                                         "done" -> total yards once the drive is finished
 *   gl:v1:d:{date}:stats            hash  "n" players finished, "sum" total yards, "y<0..100>" players per total
 *
 * Question and player ids are validated (no spaces, bounded length) before use.
 */
import { MAX_DRIVE_YARDS } from "../game";

export const KEY_PREFIX = process.env.GO_LONG_KEY_PREFIX || "gl:v1:";

export const keys = {
  counts: (questionId: string) => `${KEY_PREFIX}q:${questionId}:c`,
  wrong: (questionId: string) => `${KEY_PREFIX}q:${questionId}:w`,
  seen: (playerId: string) => `${KEY_PREFIX}p:${playerId}:seen`,
  playerDay: (date: string, playerId: string) => `${KEY_PREFIX}d:${date}:p:${playerId}`,
  dayStats: (date: string) => `${KEY_PREFIX}d:${date}:stats`,
};

const DAY = 86_400;
/** How long "already counted on this question" is remembered after the player's last answer. */
export const SEEN_TTL_SECONDS = 180 * DAY;
/** How long a player's results for a date are kept (resume, archive replays, idempotency). */
export const PLAYER_DAY_TTL_SECONDS = 8 * DAY;
/** How long a date's finished-player stats are kept. */
export const DAY_STATS_TTL_SECONDS = 800 * DAY;
/** A slot reserved this long ago without a result is considered abandoned and can be re-claimed. */
export const PENDING_STALE_MS = 15_000;
export const PENDING_PREFIX = "P:";

export function emptyByYards(): number[] {
  return new Array<number>(MAX_DRIVE_YARDS + 1).fill(0);
}
