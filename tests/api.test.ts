/**
 * Route-level tests: the real route handlers, called with Request objects,
 * against the fixture bank and an in-memory store.
 */
import { mkdtempSync, readFileSync, cpSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { POST as postAnswer } from "@/app/api/answer/route";
import { GET as getAnswers } from "@/app/api/answers/route";
import { GET as getDaily } from "@/app/api/daily/route";
import { GET as getPractice } from "@/app/api/practice/route";
import { GET as getStats } from "@/app/api/stats/route";
import { acceptKeys, decodeAccept, isAcceptedKey } from "@/lib/accept";
import { clearPromptCache } from "@/lib/api/daily-game";
import { tierForYards } from "@/lib/game";
import { pickPractice, PRACTICE_TYPE_SHARE } from "@/lib/api/practice";
import { resetBankCache } from "@/lib/bank";
import { MemoryStore, setStoreForTesting } from "@/lib/store";
import type {
  AnswerListResponse,
  AnswerRequest,
  AnswerResponse,
  ApiError,
  BankManifestFile,
  BankQuestion,
  BankShardFile,
  DailyResponse,
  DayStatsResponse,
  ManifestEntry,
  NotApplicableError,
  PlayPrompt,
  PracticeResponse,
} from "@/lib/types";

const FIXTURES = path.join(process.cwd(), "data", "fixtures");
const TODAY = "2026-11-23"; // game number 3
const NOW = new Date("2026-11-23T17:00:00Z"); // noon in New York
const BASE = "http://localhost";

function loadFixtureQuestions(dir = FIXTURES): Map<string, BankQuestion> {
  const manifest = JSON.parse(readFileSync(path.join(dir, "bank", "manifest.json"), "utf8")) as BankManifestFile;
  const out = new Map<string, BankQuestion>();
  for (let i = 0; i < manifest.shardCount; i++) {
    const shard = JSON.parse(readFileSync(path.join(dir, "bank", "shards", `${i}.json`), "utf8")) as BankShardFile;
    for (const q of shard.questions) out.set(q.id, q);
  }
  return out;
}
const QUESTIONS = loadFixtureQuestions();

let playerSeq = 0;
function newPlayer(): string {
  playerSeq++;
  return `00000000-0000-4000-8000-${String(playerSeq).padStart(12, "0")}`;
}

async function call<T>(res: Promise<Response> | Response): Promise<{ status: number; body: T; raw: string }> {
  const r = await res;
  const raw = await r.text();
  return { status: r.status, body: JSON.parse(raw) as T, raw };
}

const daily = (query = "") => call<DailyResponse>(getDaily(new Request(`${BASE}/api/daily${query}`)));
const practice = (query = "") => call<PracticeResponse>(getPractice(new Request(`${BASE}/api/practice${query}`)));
const stats = (query = "") => call<DayStatsResponse>(getStats(new Request(`${BASE}/api/stats${query}`)));
const answerList = (query: Record<string, string>) =>
  call<AnswerListResponse & ApiError>(getAnswers(new Request(`${BASE}/api/answers?${new URLSearchParams(query)}`)));
const answer = (body: Partial<AnswerRequest> | string, headers: Record<string, string> = {}) =>
  call<AnswerResponse & ApiError & Partial<NotApplicableError>>(
    postAnswer(
      new Request(`${BASE}/api/answer`, {
        method: "POST",
        headers: { "content-type": "application/json", ...headers },
        body: typeof body === "string" ? body : JSON.stringify(body),
      }),
    ),
  );

/** The most common (by prior) accepted answer, and the rarest one. */
const commonAnswer = (id: string) => QUESTIONS.get(id)!.answers[0][0];
const rareAnswer = (id: string) => QUESTIONS.get(id)!.answers.at(-1)![0];

const UNIVERSE_FILES = {
  player: "players",
  team: "teams",
  coach: "coaches",
  college: "colleges",
  superbowl: "superbowls",
} as const;
/** [id, name] of every entity in a fixture universe. */
function universeRows(type: keyof typeof UNIVERSE_FILES): [string, string][] {
  const file = JSON.parse(readFileSync(path.join(FIXTURES, "universe", `${UNIVERSE_FILES[type]}.json`), "utf8")) as {
    rows: [string, string, ...unknown[]][];
  };
  return file.rows.map((r) => [r[0], r[1]]);
}
/** An entity of the question's own type that is not one of its answers. */
function wrongAnswer(id: string): { id: string; name: string } {
  const q = QUESTIONS.get(id)!;
  const accepted = new Set(q.answers.map((a) => a[0]));
  const [entityId, name] = universeRows(q.entityType).find(([e]) => !accepted.has(e))!;
  return { id: entityId, name };
}

/** The prompt's filter lets through exactly the question's answers (up to hash collisions, none in the fixtures). */
function expectAcceptMatchesBank(play: PlayPrompt) {
  const q = QUESTIONS.get(play.id)!;
  const keys = decodeAccept(play.accept);
  const answers = new Set(q.answers.map((a) => a[0]));
  expect(keys.length).toBe(answers.size);
  expect(Array.from(keys)).toEqual(Array.from(acceptKeys(q.id, answers)));
  const passing = universeRows(q.entityType).filter(([e]) => isAcceptedKey(keys, q.id, e)).map(([e]) => e);
  expect(new Set(passing)).toEqual(answers);
}

function useDataDir(dir: string) {
  process.env.GO_LONG_DATA_DIR = dir;
  resetBankCache();
  clearPromptCache();
}

beforeAll(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  useDataDir(FIXTURES);
});
afterAll(() => {
  vi.useRealTimers();
  delete process.env.GO_LONG_DATA_DIR;
  resetBankCache();
  setStoreForTesting(undefined);
});
beforeEach(() => {
  setStoreForTesting(new MemoryStore());
});

describe("GET /api/daily", () => {
  it("serves today's five prompts without the answers, with a filter for the search box", async () => {
    const { status, body, raw } = await daily();
    expect(status).toBe(200);
    expect(body.date).toBe(TODAY);
    expect(body.number).toBe(3);
    expect(body.clockSeconds).toBe(40);
    expect(body.plays).toHaveLength(5);
    expect(body.progress).toEqual([]);
    expect(body.summary).toBeNull();
    for (const play of body.plays) {
      expect(Object.keys(play).sort()).toEqual([
        "accept",
        "category",
        "difficulty",
        "entityType",
        "hailMary",
        "id",
        "note",
        "prompt",
      ]);
      expect(QUESTIONS.has(play.id)).toBe(true);
      expectAcceptMatchesBank(play);
    }
    // No answer ids in the clear, no priors, no details.
    expect(raw).not.toMatch(/answers|prior|quality|family/);
    for (const play of body.plays) {
      for (const [id, , detail] of QUESTIONS.get(play.id)!.answers) {
        expect(raw).not.toContain(`"${id}"`);
        if (detail.length > 6) expect(raw).not.toContain(detail);
      }
    }
  });

  it("is the same for every player and request", async () => {
    const a = await daily(`?playerId=${newPlayer()}`);
    const b = await daily(`?date=${TODAY}`);
    expect(a.body.plays).toEqual(b.body.plays);
    expect(a.body.progress).toEqual([null, null, null, null, null]);
  });

  it("serves past games and rejects future dates, pre-launch dates and bad input", async () => {
    expect((await daily("?date=2026-11-21")).body.number).toBe(1);
    expect((await daily("?date=2026-11-24")).status).toBe(403);
    expect((await daily("?date=2026-11-20")).status).toBe(404);
    expect((await daily("?date=2026-02-31")).status).toBe(400);
    expect((await daily("?date=yesterday")).status).toBe(400);
    const bad = await daily("?playerId=not%20valid");
    expect(bad.status).toBe(400);
    expect(bad.body).toEqual({ error: expect.any(String) });
  });
});

describe("POST /api/answer (daily)", () => {
  it("plays a full drive in order and summarises it", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    let total = 0;
    for (let i = 0; i < 5; i++) {
      const res = await answer({ questionId: plays[i].id, entityId: rareAnswer(plays[i].id), mode: "daily", date: TODAY, playerId });
      expect(res.status).toBe(200);
      const { result, daily: d } = res.body;
      expect(result.valid).toBe(true);
      expect(result.outcome).toBe("answered");
      expect(result.yards).toBeGreaterThanOrEqual(1);
      expect(result.answer!.name).not.toBe(result.answer!.id); // name from the universe
      expect(result.reveal.totalAnswers).toBe(QUESTIONS.get(plays[i].id)!.answers.length);
      expect(result.reveal.top.length).toBeLessThanOrEqual(5);
      expect(result.reveal.deepCuts.length).toBeLessThanOrEqual(3);
      total += result.yards;
      expect(d).toMatchObject({ playIndex: i, totalYards: total, done: i === 4 });
      if (i < 4) expect(d!.summary).toBeNull();
      else {
        expect(d!.summary).toMatchObject({ date: TODAY, number: 3, totalYards: total, players: 1, beatPct: null, averageYards: null });
      }
    }
    // Rarest answers on prior-only questions are worth a lot.
    expect(total).toBeGreaterThan(60);

    // Resume after finishing.
    const resumed = (await daily(`?playerId=${playerId}`)).body;
    expect(resumed.progress.map((r) => r!.questionId)).toEqual(plays.map((p) => p.id));
    expect(resumed.summary).toMatchObject({ totalYards: total, players: 1 });
  });

  it("resumes mid-drive and returns the original result for a repeat submission", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const first = await answer({ questionId: plays[0].id, entityId: commonAnswer(plays[0].id), mode: "daily", date: TODAY, playerId });
    await answer({ questionId: plays[1].id, entityId: null, outcome: "timeout", mode: "daily", date: TODAY, playerId });

    const resumed = (await daily(`?playerId=${playerId}`)).body;
    expect(resumed.progress[0]).toEqual(first.body.result);
    expect(resumed.progress[1]).toMatchObject({ outcome: "timeout", yards: 0, valid: false, answer: null });
    expect(resumed.progress.slice(2)).toEqual([null, null, null]);
    expect(resumed.summary).toBeNull();

    const again = await answer({ questionId: plays[0].id, entityId: rareAnswer(plays[0].id), mode: "daily", date: TODAY, playerId });
    expect(again.status).toBe(200);
    expect(again.body.result).toEqual(first.body.result);
    expect(again.body.daily).toEqual({ playIndex: 0, totalYards: first.body.result.yards, done: false, summary: null });
  });

  it("keeps a played play as played when its question is replaced afterwards", async () => {
    const dir = mkdtempSync(path.join(tmpdir(), "go-long-swap-"));
    cpSync(FIXTURES, dir, { recursive: true });
    const overrides = path.join(dir, "bank", "daily-overrides.json");
    try {
      const before = ["first-overall-picks", "qb-starts:DAL", "td-from-qb:19596", "head-coaches:CLE", "sb-margin:3"];
      writeFileSync(overrides, JSON.stringify({ [TODAY]: before }));
      useDataDir(dir);
      const playerId = newPlayer();
      const played: AnswerResponse["result"][] = [];
      for (const id of before) {
        played.push((await answer({ questionId: id, entityId: commonAnswer(id), mode: "daily", date: TODAY, playerId })).body.result);
      }

      // The first play's question is taken out of the game; the other four stay.
      writeFileSync(overrides, JSON.stringify({ [TODAY]: ["sb-winners-since-1999", ...before.slice(1)] }));
      useDataDir(dir);
      const after = (await daily(`?playerId=${playerId}`)).body;
      expect(after.plays.map((p) => p.id)).toEqual(["sb-winners-since-1999", ...before.slice(1)]);
      expect(after.progress).toEqual(played);
      expect(after.progress[0]!.questionId).toBe("first-overall-picks");
      expect(after.summary).toMatchObject({ totalYards: played.reduce((a, r) => a + r.yards, 0), players: 1 });
    } finally {
      useDataDir(FIXTURES);
    }
  });

  it("refuses an answer that does not fit and leaves the play open", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const q = plays[0].id;
    const wrong = wrongAnswer(q);
    const base = { questionId: q, mode: "daily" as const, date: TODAY, playerId };

    const refused = await answer({ ...base, entityId: wrong.id });
    expect(refused.status).toBe(422);
    expect(refused.body).toEqual({
      error: `${wrong.name} is not an applicable answer for this question.`,
      code: "not-applicable",
      entity: wrong,
    });
    // Nothing leaks with the refusal, and nothing was recorded: the play is still open.
    expect(refused.raw).not.toMatch(/reveal|answers|prior/);
    expect((await daily(`?playerId=${playerId}`)).body.progress).toEqual([null, null, null, null, null]);

    // An id from another universe, or from none, has no name to show.
    const foreign = plays[0].entityType === "team" ? "19596" : "NE";
    for (const entityId of [foreign, "no-such-entity"]) {
      const unknown = await answer({ ...base, entityId });
      expect(unknown.status).toBe(422);
      expect(unknown.body).toEqual({
        error: "That is not an applicable answer for this question.",
        code: "not-applicable",
        entity: null,
      });
    }

    // The same player can still answer, is graded as the first answer and is counted once.
    const rare = rareAnswer(q);
    const ok = await answer({ ...base, entityId: rare });
    expect(ok.status).toBe(200);
    expect(ok.body.result).toMatchObject({ valid: true, outcome: "answered", sampleSize: 0 });
    expect(ok.body.daily).toMatchObject({ playIndex: 0, done: false });
    const next = await answer({ ...base, entityId: rare, playerId: newPlayer() });
    expect(next.body.result.sampleSize).toBe(1);

    // Once the play is answered, a wrong id is still refused rather than replayed.
    expect((await answer({ ...base, entityId: wrong.id })).status).toBe(422);
    expect((await answer({ ...base, entityId: rare })).body.result).toEqual(ok.body.result);
  });

  it("refuses before checking the order of plays, without consuming anything", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const ahead = await answer({ questionId: plays[3].id, entityId: wrongAnswer(plays[3].id).id, mode: "daily", date: TODAY, playerId });
    expect(ahead.status).toBe(422);
    expect((await daily(`?playerId=${playerId}`)).body.progress).toEqual([null, null, null, null, null]);
  });

  it("grades passes and timeouts as 0 yards", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const pass = await answer({ questionId: plays[0].id, entityId: null, mode: "daily", date: TODAY, playerId });
    expect(pass.status).toBe(200);
    expect(pass.body.result).toMatchObject({ valid: false, outcome: "pass", yards: 0, tier: "incomplete", answer: null });
    // The reveal shows the real answers once the play is over.
    expect(pass.body.result.reveal.top.length).toBeGreaterThan(0);
    const timeout = await answer({ questionId: plays[1].id, entityId: null, outcome: "timeout", mode: "daily", date: TODAY, playerId });
    expect(timeout.body.result).toMatchObject({ outcome: "timeout", yards: 0 });
    expect(timeout.body.daily!.totalYards).toBe(0);
  });

  it("rejects skipping ahead, questions from another day and future dates", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const skip = await answer({ questionId: plays[2].id, entityId: commonAnswer(plays[2].id), mode: "daily", date: TODAY, playerId });
    expect(skip.status).toBe(409);
    expect(skip.body.error).toMatch(/play 1/i);

    const other = [...QUESTIONS.keys()].find((id) => !plays.some((p) => p.id === id))!;
    expect((await answer({ questionId: other, entityId: null, mode: "daily", date: TODAY, playerId })).status).toBe(400);

    const future = await answer({ questionId: plays[0].id, entityId: null, mode: "daily", date: "2026-11-24", playerId });
    expect(future.status).toBe(403);
    expect((await answer({ questionId: plays[0].id, entityId: null, mode: "daily", playerId })).status).toBe(400);
  });

  it("validates the body", async () => {
    const { plays } = (await daily()).body;
    const ok = { questionId: plays[0].id, entityId: null, mode: "daily" as const, date: TODAY, playerId: newPlayer() };
    expect((await answer({ ...ok, playerId: "x" })).status).toBe(400);
    expect((await answer({ ...ok, playerId: undefined })).status).toBe(400);
    expect((await answer({ ...ok, mode: "ranked" as never })).status).toBe(400);
    expect((await answer({ ...ok, entityId: 42 as never })).status).toBe(400);
    expect((await answer({ ...ok, entityId: "a b" })).status).toBe(400);
    expect((await answer({ ...ok, outcome: "forfeit" as never })).status).toBe(400);
    expect((await answer({ ...ok, questionId: "../../etc" })).status).toBe(400);
    expect((await answer("not json")).status).toBe(400);
    expect((await answer("[]")).status).toBe(400);
    const big = await answer({ ...ok, padding: "x".repeat(5000) } as never);
    expect(big.status).toBe(413);
    expect(big.body).toEqual({ error: "Request body too large." });
  });

  it("grades each player against the players before them and counts each player once", async () => {
    const { plays } = (await daily()).body;
    const q = plays[0].id;
    const rare = rareAnswer(q);
    const a = newPlayer();
    const first = await answer({ questionId: q, entityId: rare, mode: "daily", date: TODAY, playerId: a });
    await answer({ questionId: q, entityId: rare, mode: "daily", date: TODAY, playerId: a }); // repeat: no recount
    expect((await answer({ questionId: q, entityId: rare, mode: "practice", playerId: a })).status).toBe(200); // same player, same question: no recount
    const second = await answer({ questionId: q, entityId: rare, mode: "daily", date: TODAY, playerId: newPlayer() });
    expect(first.body.result.sampleSize).toBe(0);
    expect(second.body.result.sampleSize).toBe(1);
    expect(second.body.result.share).toBeGreaterThan(first.body.result.share);
    expect(second.body.result.rarity).toBeLessThan(first.body.result.rarity);
  });
});

describe("GET /api/answers", () => {
  it("lists every answer with its tier once the drive is over, and not before", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const q = plays[0].id;
    const query = { questionId: q, date: TODAY, playerId };

    expect((await answerList(query)).status).toBe(403); // not started
    for (let i = 0; i < 4; i++)
      await answer({ questionId: plays[i].id, entityId: commonAnswer(plays[i].id), mode: "daily", date: TODAY, playerId });
    const early = await answerList(query);
    expect(early.status).toBe(403); // one play still to go
    expect(early.body.error).toMatch(/finish/i);
    await answer({ questionId: plays[4].id, entityId: null, outcome: "pass", mode: "daily", date: TODAY, playerId });

    const res = await answerList(query);
    expect(res.status).toBe(200);
    const bank = QUESTIONS.get(q)!;
    expect(res.body.questionId).toBe(q);
    expect(res.body.sampleSize).toBe(1);
    expect(res.body.hailMary).toBe(bank.hailMary ?? null);
    expect(res.body.answers).toHaveLength(bank.answers.length);
    expect(new Set(res.body.answers.map((a) => a[0]))).toEqual(new Set(bank.answers.map((a) => a[0])));
    // Most common first: the answer this player gave leads, worth the fewest yards.
    expect(res.body.answers[0][0]).toBe(commonAnswer(q));
    for (let i = 1; i < res.body.answers.length; i++) {
      expect(res.body.answers[i][3]).toBeLessThanOrEqual(res.body.answers[i - 1][3]);
      expect(res.body.answers[i][4]).toBeGreaterThanOrEqual(res.body.answers[i - 1][4]);
    }
    for (const [id, name, , share, yards, tier] of res.body.answers) {
      expect(name).not.toBe(id);
      expect(share).toBeGreaterThan(0);
      expect(yards).toBeGreaterThanOrEqual(1);
      expect(yards).toBeLessThanOrEqual(20);
      expect(tier).toBe(tierForYards(yards).key);
    }
  });

  it("validates its input and only serves that day's questions", async () => {
    const playerId = newPlayer();
    const { plays } = (await daily()).body;
    const notToday = [...QUESTIONS.keys()].find((id) => !plays.some((p) => p.id === id))!;
    expect((await answerList({ questionId: plays[0].id, date: TODAY, playerId: "nope" })).status).toBe(400);
    expect((await answerList({ questionId: "", date: TODAY, playerId })).status).toBe(400);
    expect((await answerList({ questionId: notToday, date: TODAY, playerId })).status).toBe(400);
    expect((await answerList({ questionId: plays[0].id, date: "2099-01-01", playerId })).status).toBe(403);
    expect((await answerList({ questionId: plays[0].id, date: "2026-13-01", playerId })).status).toBe(400);
  });

  it("serves practice questions without a finished drive", async () => {
    const { play } = (await practice()).body;
    const res = await answerList({ questionId: play.id, mode: "practice" });
    expect(res.status).toBe(200);
    expect(res.body.answers).toHaveLength(QUESTIONS.get(play.id)!.answers.length);
    expect(res.body.hailMary).toBe(QUESTIONS.get(play.id)!.hailMary ?? null);
    expect((await answerList({ questionId: play.id, mode: "nope" })).status).toBe(400);
  });
});

describe("day stats", () => {
  it("fills in beatPct, averages and the histogram once five players have finished", async () => {
    const { plays } = (await daily()).body;
    const totals: number[] = [];
    let last: AnswerResponse | null = null;
    for (let p = 0; p < 5; p++) {
      const playerId = newPlayer();
      let total = 0;
      for (let i = 0; i < 5; i++) {
        // Player p answers the first p plays with a correct answer and passes the rest.
        const entityId = i < p ? commonAnswer(plays[i].id) : null;
        last = (await answer({ questionId: plays[i].id, entityId, mode: "daily", date: TODAY, playerId })).body;
        total += last.result.yards;
      }
      totals.push(total);
      if (p < 4) expect(last!.daily!.summary!.beatPct).toBeNull();
    }
    const summary = last!.daily!.summary!;
    expect(summary.players).toBe(5);
    expect(summary.averageYards).toBeCloseTo(totals.reduce((a, b) => a + b) / 5, 1);
    expect(summary.beatPct).toBe(1); // the last player answered the most

    const s = await stats();
    expect(s.status).toBe(200);
    expect(s.body).toMatchObject({ date: TODAY, number: 3, players: 5 });
    expect(s.body.histogram).toHaveLength(21);
    expect(s.body.histogram.reduce((a, b) => a + b)).toBe(5);
    expect(s.body.histogram[0]).toBe(5); // common answers gain about a yard each: every total is 0-4

    expect((await stats("?date=2026-11-24")).status).toBe(403);
    expect((await stats("?date=2026-11-21")).body).toMatchObject({ players: 0, averageYards: null });
  });
});

describe("practice", () => {
  it("serves prompts honouring category and exclude", async () => {
    const { status, body, raw } = await practice();
    expect(status).toBe(200);
    expect(body.clockSeconds).toBe(40);
    expect(Object.keys(body.play).sort()).toEqual([
      "accept",
      "category",
      "difficulty",
      "entityType",
      "hailMary",
      "id",
      "note",
      "prompt",
    ]);
    expect(raw).not.toMatch(/answers|prior/);
    expectAcceptMatchesBank(body.play);
    expect((await practice("?category=superbowl")).body.play).toMatchObject({ id: "sb-margin:3", entityType: "superbowl" });

    for (let i = 0; i < 10; i++) expect((await practice("?category=coaches")).body.play.id).toBe("head-coaches:CLE");
    const all = [...QUESTIONS.keys()];
    const keep = all[3];
    const exclude = all.filter((id) => id !== keep).join(",");
    for (let i = 0; i < 10; i++) expect((await practice(`?exclude=${encodeURIComponent(exclude)}`)).body.play.id).toBe(keep);
    // Everything excluded: start over instead of failing.
    expect((await practice(`?exclude=${encodeURIComponent(all.join(","))}`)).status).toBe(200);

    expect((await practice("?category=baseball")).status).toBe(400);
    expect((await practice("?exclude=a%20b")).status).toBe(400);
  });

  it("grades practice answers without daily state", async () => {
    const id = "head-coaches:CLE";
    const res = await answer({ questionId: id, entityId: commonAnswer(id), mode: "practice", playerId: newPlayer() });
    expect(res.status).toBe(200);
    expect(res.body.result.valid).toBe(true);
    expect(res.body.daily).toBeUndefined();
    expect((await answer({ questionId: "no-such:question", entityId: null, mode: "practice", playerId: newPlayer() })).status).toBe(404);
  });

  it("refuses a practice answer that does not fit and counts nothing", async () => {
    const id = "sb-margin:3";
    const playerId = newPlayer();
    const refused = await answer({ questionId: id, entityId: "sb-48", mode: "practice", playerId });
    expect(refused.status).toBe(422);
    expect(refused.body).toEqual({
      error: "Super Bowl XLVIII is not an applicable answer for this question.",
      code: "not-applicable",
      entity: { id: "sb-48", name: "Super Bowl XLVIII" },
    });
    // Not marked as having answered: the same player's real answer is the first one counted.
    const ok = await answer({ questionId: id, entityId: "sb-42", mode: "practice", playerId });
    expect(ok.body.result).toMatchObject({ valid: true, sampleSize: 0, answer: { id: "sb-42", name: "Super Bowl XLII" } });
    expect((await answer({ questionId: id, entityId: "sb-42", mode: "practice", playerId: newPlayer() })).body.result.sampleSize).toBe(1);
    // A pass is still a pass.
    const pass = await answer({ questionId: id, entityId: null, mode: "practice", playerId: newPlayer() });
    expect(pass.body.result).toMatchObject({ valid: false, outcome: "pass", yards: 0 });
  });
});

describe("practice mix", () => {
  const entry = (id: string, entityType: ManifestEntry["entityType"], quality = 80): ManifestEntry => ({
    id,
    shard: 0,
    family: "f",
    category: "stats",
    entityType,
    difficulty: 2,
    quality,
    n: 10,
  });

  it("draws the answer type by share, then a question of that type by quality", () => {
    // 95 player questions and 5 team questions: left to quality alone, teams would be 5% of practice.
    const pool = [
      ...Array.from({ length: 95 }, (_, i) => entry(`p${i}`, "player")),
      ...Array.from({ length: 5 }, (_, i) => entry(`t${i}`, "team")),
    ];
    const share = PRACTICE_TYPE_SHARE.team / (PRACTICE_TYPE_SHARE.team + PRACTICE_TYPE_SHARE.player);
    let teams = 0;
    const draws = 1000;
    for (let i = 0; i < draws; i++) {
      if (pickPractice(pool, (i + 0.5) / draws, 0.5).entityType === "team") teams++;
    }
    expect(teams / draws).toBeCloseTo(share, 2);
    // Only types the pool has are drawn; one type left means that type.
    expect(pickPractice(pool.slice(0, 95), 0.999, 0.5).entityType).toBe("player");
    // Within a type, quality still decides: a 95 beats a 45 almost always.
    const two = [entry("low", "team", 45), entry("high", "team", 95)];
    expect(pickPractice(two, 0.5, 0.5).id).toBe("high");
  });
});

describe("practice on a larger bank", () => {
  let dir: string;
  beforeAll(() => {
    // 54 questions: the 9 fixtures cloned 6 times under new ids.
    dir = mkdtempSync(path.join(tmpdir(), "go-long-bank-"));
    cpSync(path.join(FIXTURES, "universe"), path.join(dir, "universe"), { recursive: true });
    mkdirSync(path.join(dir, "bank", "shards"), { recursive: true });
    const manifest = JSON.parse(readFileSync(path.join(FIXTURES, "bank", "manifest.json"), "utf8")) as BankManifestFile;
    const questions: BankQuestion[] = [];
    for (let k = 0; k < 6; k++) {
      for (const q of QUESTIONS.values()) questions.push({ ...q, id: `${q.id}--${k}`, family: `${q.family}--${k}` });
    }
    writeFileSync(path.join(dir, "bank", "shards", "0.json"), JSON.stringify({ questions }));
    const byId = new Map(manifest.questions.map((m) => [m.id, m]));
    writeFileSync(
      path.join(dir, "bank", "manifest.json"),
      JSON.stringify({
        ...manifest,
        shardCount: 1,
        questions: questions.map((q) => ({ ...byId.get(q.id.split("--")[0])!, id: q.id, family: q.family, shard: 0 })),
      }),
    );
    useDataDir(dir);
  });
  afterAll(() => useDataDir(FIXTURES));

  it("never serves or grades a question from a live daily game", async () => {
    const live = new Set<string>();
    for (const date of ["2026-11-22", TODAY]) for (const p of (await daily(`?date=${date}`)).body.plays) live.add(p.id);
    for (let i = 0; i < 60; i++) expect(live.has((await practice()).body.play.id)).toBe(false);
    const id = [...live][0];
    const res = await answer({ questionId: id, entityId: null, mode: "practice", playerId: newPlayer() });
    expect(res.status).toBe(403);
    const list = await answerList({ questionId: id, mode: "practice" });
    expect(list.status).toBe(403);
    expect(list.body.error).toMatch(/daily game/);
    expect(list.body.answers).toBeUndefined();
  });
});
