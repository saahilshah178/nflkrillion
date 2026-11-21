/** Strict game-date helpers (YYYY-MM-DD, calendar dates, no time zone). */
import { GAME_EPOCH, gameDateFor, gameNumberFor } from "./game";

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/** True for a real calendar date in YYYY-MM-DD form ("2026-02-31" is rejected). */
export function isStrictDate(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const m = DATE_RE.exec(value);
  if (!m) return false;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.toISOString().slice(0, 10) === value;
}

/** Add whole days to a YYYY-MM-DD date. */
export function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** YYYY-MM-DD of a 0-based day index counted from GAME_EPOCH. */
export function dateForDayIndex(dayIndex: number): string {
  return addDays(GAME_EPOCH, dayIndex);
}

/** 0-based day index (game number - 1). */
export function dayIndexFor(date: string): number {
  return gameNumberFor(date) - 1;
}

/** Today's game day. Separate function so it is obvious where "now" enters. */
export function todayGameDate(now: Date = new Date()): string {
  return gameDateFor(now);
}
