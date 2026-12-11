import type { AnswerCounts } from "../scoring";
import type { AnswerResult } from "../types";

/** How an answer feeds the per-question counts. */
export type CountKind =
  /** An accepted answer: counts toward share and N. */
  | "correct"
  /**
   * A wrong answer by a known entity id: recorded separately for analysis.
   * No longer written: POST /api/answer refuses an answer that does not fit the
   * question before it reaches the store (lib/api/answer.ts). The stores still
   * understand it, and counts written earlier stay where they are.
   */
  | "wrong"
  /** Pass, timeout, or an unknown id: nothing is counted. */
  | "none";

export interface AnswerRecord {
  questionId: string;
  playerId: string;
  entityId: string | null;
  kind: CountKind;
}

/** Finished-player stats for one date. */
export interface DayStats {
  players: number;
  /** Sum of finished players' total yards. */
  totalYards: number;
  /** byYards[y] = players who finished with exactly y yards, y = 0..MAX_DRIVE_YARDS. */
  byYards: number[];
}

export type DailyClaim =
  /** Slot reserved and the answer counted (once per player and question). `countsBefore` excludes it. */
  | { status: "claimed"; countsBefore: AnswerCounts; previous: AnswerResult[] }
  /** This play already has a stored result: return it unchanged. */
  | { status: "answered"; result: AnswerResult }
  /** Another request for the same play is being graded right now. */
  | { status: "pending" }
  /** An earlier play has not been answered yet. */
  | { status: "out-of-order"; nextIndex: number };

export interface DailyCommit {
  date: string;
  playerId: string;
  playIndex: number;
  result: AnswerResult;
  /** Total yards when this is the final play of the drive; null otherwise. */
  finalTotalYards: number | null;
}

export interface DailyCommitOutcome {
  /** The stored result (normally `result`; the earlier one if another request won a race). */
  result: AnswerResult;
  /** Day stats after this player's drive was recorded; null unless the drive is finished. */
  stats: DayStats | null;
}

export interface DailyProgress {
  /** Index = play index; null = not answered (or still being graded). */
  results: (AnswerResult | null)[];
  /** Total yards once the drive is finished, else null. */
  finishedYards: number | null;
  stats: DayStats;
}

/**
 * Everything the game persists. Implementations must make each method atomic
 * with respect to concurrent calls for the same player.
 */
export interface GameStore {
  readonly kind: "memory" | "redis";
  /**
   * Practice: read the question's counts, then count this answer unless this
   * player has already been counted on this question. Returns counts before.
   */
  recordAnswer(record: AnswerRecord): Promise<AnswerCounts>;
  /**
   * Daily: check ordering and idempotency for (date, player, playIndex), reserve
   * the slot, then behave like recordAnswer. One atomic step.
   */
  claimDailyPlay(date: string, playIndex: number, record: AnswerRecord): Promise<DailyClaim>;
  /** Daily: store the graded result; on the final play, add the drive to the day's stats once. */
  commitDailyPlay(commit: DailyCommit): Promise<DailyCommitOutcome>;
  getDailyProgress(date: string, playerId: string): Promise<DailyProgress>;
  getDayStats(date: string): Promise<DayStats>;
  /** Correct-answer counts of a question so far (read only). */
  getCounts(questionId: string): Promise<AnswerCounts>;
}
