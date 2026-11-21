/**
 * Local persistence: anonymous player id, today's drive, play clocks, finished
 * drive history (for Stats) and practice settings. Every access tolerates
 * storage being unavailable (private mode, quota) by degrading to memory.
 */
import type { AnswerResult, DriveSummary, TierKey } from "../types";

const PREFIX = "goLong.";
const memory = new Map<string, string>();

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(PREFIX + key);
  } catch {
    return memory.get(key) ?? null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(PREFIX + key);
    else window.localStorage.setItem(PREFIX + key, value);
  } catch {
    if (value === null) memory.delete(key);
    else memory.set(key, value);
  }
}

export function readJson<T>(key: string, fallback: T): T {
  const raw = read(key);
  if (raw === null) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function writeJson(key: string, value: unknown): void {
  write(key, value === undefined ? null : JSON.stringify(value));
}

function keys(): string[] {
  try {
    const out: string[] = [];
    for (let i = 0; i < window.localStorage.length; i++) {
      const k = window.localStorage.key(i);
      if (k?.startsWith(PREFIX)) out.push(k.slice(PREFIX.length));
    }
    return out;
  } catch {
    return [...memory.keys()];
  }
}

// ---------------------------------------------------------------------------
// Player id
// ---------------------------------------------------------------------------

function uuid(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export function getPlayerId(): string {
  let id = read("playerId");
  if (!id) {
    id = uuid();
    write("playerId", id);
  }
  return id;
}

// ---------------------------------------------------------------------------
// Today's drive
// ---------------------------------------------------------------------------

export interface LocalDrive {
  date: string;
  number: number;
  /** Question ids in play order, so a stale record cannot be applied to another game. */
  questionIds: string[];
  progress: (AnswerResult | null)[];
  summary: DriveSummary | null;
}

export function loadDrive(date: string): LocalDrive | null {
  const drive = readJson<LocalDrive | null>(`drive.${date}`, null);
  return drive && drive.date === date ? drive : null;
}

export function saveDrive(drive: LocalDrive): void {
  writeJson(`drive.${drive.date}`, drive);
}

/** Forget drives and clocks from other days (history is kept separately). */
export function pruneOtherDays(today: string): void {
  for (const k of keys()) {
    const m = /^(drive|clock)\.(\d{4}-\d{2}-\d{2})/.exec(k);
    if (m && m[2] !== today) write(k, null);
  }
}

// ---------------------------------------------------------------------------
// Play clock: the moment a play was first shown, so reloads cannot add time.
// ---------------------------------------------------------------------------

export function clockKey(scope: string, questionId: string): string {
  return `clock.${scope}.${questionId}`;
}

/** Start time for a play, recording `now` if this is the first time it is shown. */
export function startClock(key: string, now: number): number {
  const existing = Number(read(key));
  if (Number.isFinite(existing) && existing > 0) return existing;
  write(key, String(now));
  return now;
}

export function peekClock(key: string): number | null {
  const v = Number(read(key));
  return Number.isFinite(v) && v > 0 ? v : null;
}

export function clearClock(key: string): void {
  write(key, null);
}

// ---------------------------------------------------------------------------
// History (Stats)
// ---------------------------------------------------------------------------

export interface HistoryEntry {
  date: string;
  number: number;
  totalYards: number;
  plays: { yards: number; tier: TierKey }[];
}

export function loadHistory(): HistoryEntry[] {
  const list = readJson<HistoryEntry[]>("history", []);
  return Array.isArray(list) ? list : [];
}

export function recordHistory(entry: HistoryEntry): void {
  const list = loadHistory().filter((e) => e.date !== entry.date);
  list.push(entry);
  list.sort((a, b) => a.date.localeCompare(b.date));
  writeJson("history", list);
}

// ---------------------------------------------------------------------------
// Practice
// ---------------------------------------------------------------------------

export interface PracticeState {
  recent: string[];
  plays: number;
  yards: number;
  clock: boolean;
}

export function loadPractice(): PracticeState {
  const s = readJson<Partial<PracticeState>>("practice", {});
  return {
    recent: Array.isArray(s.recent) ? s.recent : [],
    plays: s.plays ?? 0,
    yards: s.yards ?? 0,
    clock: s.clock ?? true,
  };
}

export function savePractice(state: PracticeState): void {
  writeJson("practice", { ...state, recent: state.recent.slice(-40) });
}
