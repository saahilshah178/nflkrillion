/**
 * In-browser mock of the Go Long API, used only when NEXT_PUBLIC_MOCK_API=1.
 *
 * Serves the fixture questions, grades answers for real against their answer
 * sets with the README formula (share blends real counts with the prior,
 * rarity is the share of strictly more common answers), refuses answers that
 * do not fit the question the way the server does (422 "not-applicable"),
 * keeps answer counts and per-player progress in localStorage so reloads
 * resume, and simulates a crowd of finished drives so the summary has
 * comparisons.
 *
 * Test hooks (browser console / Playwright):
 *   window.__goLongMockFail = n     fail the next n calls as if offline
 *   window.__goLongMockRefuse = n   refuse the next n answers as not applicable, even if they fit
 *   localStorage["goLong.mock.crowd"] = "0"   no simulated crowd (beatPct null)
 */
import shard0 from "../../../data/fixtures/bank/shards/0.json";
import shard1 from "../../../data/fixtures/bank/shards/1.json";
import { encodeAccept } from "../accept";
import {
  driveResultForYards,
  gameDateFor,
  gameNumberFor,
  PLAY_CLOCK_SECONDS,
  PLAYS_PER_DRIVE,
  HAIL_MARY_YARDS,
  PRIOR_STRENGTH,
  tierForYards,
  yardsForRarity,
} from "../game";
import type {
  AnswerListResponse,
  AnswerRequest,
  AnswerResponse,
  AnswerResult,
  BankQuestion,
  DailyResponse,
  DayStatsResponse,
  DriveSummary,
  EntityType,
  PlayPrompt,
  PlayerUniverseFile,
  PracticeResponse,
  RevealAnswer,
  SimpleUniverseFile,
} from "../types";
import { ApiError, type GoLongApi } from "./api";

const BANK: BankQuestion[] = [
  ...(shard0 as { questions: BankQuestion[] }).questions,
  ...(shard1 as { questions: BankQuestion[] }).questions,
];
const byId = new Map(BANK.map((q) => [q.id, q]));

const STORE_KEY = "goLong.mock";

interface MockStore {
  counts: Record<string, Record<string, number>>;
  /** date -> playerId -> results by play index */
  progress: Record<string, Record<string, (AnswerResult | null)[]>>;
  /** date -> playerId -> total yards */
  finished: Record<string, Record<string, number>>;
}

function loadStore(): MockStore {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (raw) return JSON.parse(raw) as MockStore;
  } catch {}
  return { counts: seedCounts(), progress: {}, finished: {} };
}

function saveStore(s: MockStore) {
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify(s));
  } catch {}
}

function hash(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rng(seed: number) {
  let a = seed || 1;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Give half the questions a real-looking answer history so both rarity wordings show up. */
function seedCounts(): MockStore["counts"] {
  const counts: MockStore["counts"] = {};
  BANK.forEach((q, i) => {
    if (i % 2 === 0) return;
    const rand = rng(hash(q.id));
    const total = 180 + Math.floor(rand() * 400);
    const c: Record<string, number> = {};
    for (const [id, prior] of q.answers) {
      const n = Math.round((prior / 1_000_000) * total * (0.4 + rand() * 1.2));
      if (n > 0) c[id] = n;
    }
    counts[q.id] = c;
  });
  return counts;
}

const toPrompt = (q: BankQuestion): PlayPrompt => ({
  id: q.id,
  prompt: q.prompt,
  note: q.note,
  category: q.category,
  entityType: q.entityType,
  difficulty: q.difficulty,
  accept: encodeAccept(
    q.id,
    q.answers.map(([id]) => id),
  ),
  hailMary: Boolean(q.hailMary),
});

function dailyQuestions(date: string): BankQuestion[] {
  return [...BANK]
    .sort((a, b) => hash(`${date}:${a.id}`) - hash(`${date}:${b.id}`))
    .slice(0, PLAYS_PER_DRIVE);
}

const FILES: Record<EntityType, string> = {
  player: "/universe/players.json",
  team: "/universe/teams.json",
  coach: "/universe/coaches.json",
  college: "/universe/colleges.json",
  superbowl: "/universe/superbowls.json",
};
const nameCache = new Map<EntityType, Promise<Map<string, string>>>();
function names(type: EntityType): Promise<Map<string, string>> {
  let p = nameCache.get(type);
  if (!p) {
    p = fetch(FILES[type])
      .then((r) => r.json() as Promise<PlayerUniverseFile | SimpleUniverseFile>)
      .then((f) => new Map(f.rows.map((r) => [r[0], r[1] as string])));
    nameCache.set(type, p);
  }
  return p;
}

declare global {
  interface Window {
    __goLongMockFail?: number;
    __goLongMockRefuse?: number;
  }
}

/** Like the server: an entity that is not an accepted answer is refused and nothing is recorded. */
async function refuseUnlessApplicable(q: BankQuestion, entityId: string | null): Promise<void> {
  if (entityId === null) return;
  let forced = false;
  if (window.__goLongMockRefuse && window.__goLongMockRefuse > 0) {
    window.__goLongMockRefuse -= 1;
    forced = true;
  }
  if (!forced && q.answers.some(([id]) => id === entityId)) return;
  const name = (await names(q.entityType).catch(() => new Map<string, string>())).get(entityId);
  throw new ApiError(
    422,
    name === undefined ? "That is not an applicable answer for this question." : `${name} is not an applicable answer for this question.`,
    { code: "not-applicable", entity: name === undefined ? null : { id: entityId, name } },
  );
}

async function latency<T>(fn: () => Promise<T> | T): Promise<T> {
  await new Promise((r) => setTimeout(r, 180 + Math.random() * 220));
  if (window.__goLongMockFail && window.__goLongMockFail > 0) {
    window.__goLongMockFail -= 1;
    throw new ApiError(0, "offline");
  }
  return fn();
}

function shares(q: BankQuestion, counts: Record<string, number>) {
  const n = Object.values(counts).reduce((a, b) => a + b, 0);
  const k = PRIOR_STRENGTH;
  const list = q.answers.map(([id, prior, detail]) => ({
    id,
    detail,
    share: ((counts[id] ?? 0) + (k * prior) / 1_000_000) / (n + k),
  }));
  list.sort((a, b) => b.share - a.share);
  const rarity = new Map<string, number>();
  let above = 0;
  for (let i = 0; i < list.length; ) {
    let j = i;
    let tie = 0;
    while (j < list.length && list[j].share === list[i].share) tie += list[j++].share;
    for (let x = i; x < j; x++) rarity.set(list[x].id, Math.min(1, above));
    above += tie;
    i = j;
  }
  return { n, list, rarity };
}

async function grade(q: BankQuestion, req: AnswerRequest, store: MockStore): Promise<AnswerResult> {
  const counts = (store.counts[q.id] ??= {});
  const { n, list, rarity } = shares(q, counts);
  const nameMap = await names(q.entityType);
  const reveal = (a: (typeof list)[number]): RevealAnswer => ({
    id: a.id,
    name: nameMap.get(a.id) ?? a.id,
    detail: a.detail,
    share: a.share,
    yards: yardsForRarity(rarity.get(a.id) ?? 0),
  });
  const chosen = req.entityId ? list.find((a) => a.id === req.entityId) : undefined;
  const deep = list.slice(-Math.min(12, list.length)).filter((a) => a.id !== req.entityId);
  const rand = rng(hash(`${q.id}:${req.playerId}`));
  const deepCuts = deep
    .map((a) => ({ a, r: rand() }))
    .sort((x, y) => x.r - y.r)
    .slice(0, 3)
    .map((x) => reveal(x.a))
    .sort((x, y) => x.share - y.share);
  const outcome = req.entityId ? "answered" : (req.outcome ?? "pass");
  const hailMary = Boolean(chosen && q.hailMary === chosen.id);
  const yards = hailMary ? HAIL_MARY_YARDS : chosen ? yardsForRarity(rarity.get(chosen.id) ?? 0) : 0;
  const result: AnswerResult = {
    questionId: q.id,
    valid: Boolean(chosen),
    outcome,
    yards,
    tier: tierForYards(yards).key,
    answer: req.entityId
      ? { id: req.entityId, name: nameMap.get(req.entityId) ?? req.entityId, detail: chosen?.detail ?? "" }
      : null,
    share: chosen?.share ?? 0,
    rarity: chosen ? (rarity.get(chosen.id) ?? 0) : 0,
    sampleSize: n,
    reveal: { totalAnswers: q.answers.length, top: list.slice(0, 5).map(reveal), deepCuts },
    ...(hailMary ? { hailMary: true } : {}),
  };
  if (chosen) counts[chosen.id] = (counts[chosen.id] ?? 0) + 1;
  return result;
}

function crowd(date: string, store: MockStore, exclude: string): number[] {
  const real = Object.entries(store.finished[date] ?? {})
    .filter(([pid]) => pid !== exclude)
    .map(([, y]) => y);
  let off = false;
  try {
    off = window.localStorage.getItem("goLong.mock.crowd") === "0";
  } catch {}
  if (off) return real;
  const rand = rng(hash(`crowd:${date}`));
  const sim: number[] = [];
  for (let i = 0; i < 260; i++) {
    let y = 0;
    for (let p = 0; p < PLAYS_PER_DRIVE; p++) y += rand() < 0.22 ? 0 : 1 + Math.round(rand() * rand() * 19);
    sim.push(y);
  }
  return [...sim, ...real];
}

function summarize(date: string, playerId: string, store: MockStore): DriveSummary {
  const total = store.finished[date][playerId];
  const others = crowd(date, store, playerId);
  const enough = others.length >= 20;
  const all = [...others, total];
  return {
    date,
    number: gameNumberFor(date),
    totalYards: total,
    result: driveResultForYards(total).key,
    players: all.length,
    beatPct: enough ? others.filter((y) => y < total).length / others.length : null,
    averageYards: enough ? all.reduce((a, b) => a + b, 0) / all.length : null,
  };
}

export const mockApi: GoLongApi = {
  daily: ({ date, playerId }) =>
    latency(() => {
      const d = date ?? gameDateFor();
      const qs = dailyQuestions(d);
      const store = loadStore();
      const progress = store.progress[d]?.[playerId] ?? [];
      const done = store.finished[d]?.[playerId] !== undefined;
      const res: DailyResponse = {
        date: d,
        number: gameNumberFor(d),
        plays: qs.map(toPrompt),
        clockSeconds: PLAY_CLOCK_SECONDS,
        progress: qs.map((_, i) => progress[i] ?? null),
        summary: done ? summarize(d, playerId, store) : null,
      };
      return res;
    }),

  answer: (req) =>
    latency(async () => {
      const q = byId.get(req.questionId);
      if (!q) throw new ApiError(404, "Unknown question");
      if (!req.playerId) throw new ApiError(400, "playerId is required");
      await refuseUnlessApplicable(q, req.entityId);
      const store = loadStore();
      if (req.mode === "practice") {
        const result = await grade(q, req, store);
        saveStore(store);
        return { result };
      }
      const date = req.date ?? gameDateFor();
      const qs = dailyQuestions(date);
      const playIndex = qs.findIndex((x) => x.id === q.id);
      if (playIndex < 0) throw new ApiError(400, "That question is not part of this game");
      const mine = ((store.progress[date] ??= {})[req.playerId] ??= qs.map(() => null));
      // Idempotent per play: a repeat submission returns the stored result.
      const result = mine[playIndex] ?? (await grade(q, req, store));
      mine[playIndex] = result;
      const totalYards = mine.reduce((a, r) => a + (r?.yards ?? 0), 0);
      const done = mine.every(Boolean);
      if (done) (store.finished[date] ??= {})[req.playerId] = totalYards;
      saveStore(store);
      const response: AnswerResponse = {
        result,
        daily: { playIndex, totalYards, done, summary: done ? summarize(date, req.playerId, store) : null },
      };
      return response;
    }),

  practice: ({ exclude }) =>
    latency(() => {
      const skip = new Set(exclude);
      let pool = BANK.filter((q) => !skip.has(q.id));
      if (!pool.length) pool = BANK.filter((q) => q.id !== exclude[exclude.length - 1]);
      const q = pool[Math.floor(Math.random() * pool.length)];
      const res: PracticeResponse = { play: toPrompt(q), clockSeconds: PLAY_CLOCK_SECONDS };
      return res;
    }),

  dayStats: ({ date }) =>
    latency(() => {
      const store = loadStore();
      const all = crowd(date, store, "");
      const histogram = Array.from({ length: 21 }, () => 0);
      for (const y of all) histogram[Math.min(20, Math.floor(y / 5))] += 1;
      const res: DayStatsResponse = {
        date,
        number: gameNumberFor(date),
        players: all.length,
        averageYards: all.length >= 20 ? all.reduce((a, b) => a + b, 0) / all.length : null,
        histogram,
      };
      return res;
    }),

  answerList: (p) =>
    latency(async () => {
      const q = byId.get(p.questionId);
      if (!q) throw new ApiError(404, "Unknown question.");
      const store = loadStore();
      if (p.mode === "daily") {
        if (!dailyQuestions(p.date).some((x) => x.id === q.id))
          throw new ApiError(400, `That question is not part of the ${p.date} game.`);
        if (store.finished[p.date]?.[p.playerId] === undefined)
          throw new ApiError(403, "Finish the drive to see every answer.");
      }
      const { n, list, rarity } = shares(q, store.counts[q.id] ?? {});
      const nameMap = await names(q.entityType);
      const res: AnswerListResponse = {
        questionId: q.id,
        sampleSize: n,
        answers: list.map((a) => {
          const yards = yardsForRarity(rarity.get(a.id) ?? 0);
          return [a.id, nameMap.get(a.id) ?? a.id, a.detail, a.share, yards, tierForYards(yards).key];
        }),
        hailMary: q.hailMary ?? null,
      };
      return res;
    }),
};
