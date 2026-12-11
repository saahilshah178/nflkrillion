import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { redisServerAvailable, startRedisShim, type RedisShim } from "../../../tests/helpers/redis-shim";
import { MAX_DRIVE_YARDS } from "../game";
import type { AnswerResult } from "../types";
import { FallbackStore } from "./index";
import { PENDING_STALE_MS } from "./keys";
import { MemoryStore } from "./memory";
import { RedisStore } from "./redis";
import type { AnswerRecord, GameStore } from "./types";

const DATE = "2026-11-21";
const P1 = "11111111-1111-4111-8111-111111111111";
const P2 = "22222222-2222-4222-8222-222222222222";
const P3 = "33333333-3333-4333-8333-333333333333";

function result(questionId: string, yards: number): AnswerResult {
  return {
    questionId,
    valid: yards > 0,
    outcome: "answered",
    yards,
    tier: yards > 0 ? "sneak" : "incomplete",
    answer: null,
    share: 0,
    rarity: 0,
    sampleSize: 0,
    reveal: { totalAnswers: 0, top: [], deepCuts: [] },
  };
}

function rec(questionId: string, playerId: string, entityId: string | null, kind: AnswerRecord["kind"] = "correct"): AnswerRecord {
  return { questionId, playerId, entityId, kind };
}

/** Plays a whole drive for one player: claim + commit each of five plays. */
async function playDrive(store: GameStore, playerId: string, yards: number[]) {
  let total = 0;
  let last = null;
  for (let i = 0; i < yards.length; i++) {
    const claim = await store.claimDailyPlay(DATE, i, rec(`q${i}`, playerId, "A"));
    expect(claim.status).toBe("claimed");
    total += yards[i];
    last = await store.commitDailyPlay({
      date: DATE,
      playerId,
      playIndex: i,
      result: result(`q${i}`, yards[i]),
      finalTotalYards: i === yards.length - 1 ? total : null,
    });
  }
  return last!;
}

function contract(name: string, make: (clock: { now: number }) => Promise<GameStore>) {
  describe(`${name} store`, () => {
    let clock: { now: number };
    let store: GameStore;
    beforeEach(async () => {
      clock = { now: 1_000_000 };
      store = await make(clock);
    });

    it("returns counts before the answer and counts each player once per question", async () => {
      expect(await store.recordAnswer(rec("q", P1, "A"))).toEqual({});
      expect(await store.recordAnswer(rec("q", P1, "A"))).toEqual({ A: 1 }); // repeat: not counted again
      expect(await store.recordAnswer(rec("q", P1, "B"))).toEqual({ A: 1 }); // a different answer: still not counted
      expect(await store.recordAnswer(rec("q", P2, "A"))).toEqual({ A: 1 });
      expect(await store.recordAnswer(rec("q", P2, null, "none"))).toEqual({ A: 2 });
      expect(await store.recordAnswer(rec("other", P1, "A"))).toEqual({});
    });

    it("reads a question's counts without recording anything", async () => {
      expect(await store.getCounts("q")).toEqual({});
      await store.recordAnswer(rec("q", P1, "A"));
      await store.recordAnswer(rec("q", P2, "B"));
      await store.recordAnswer(rec("q", P3, "W", "wrong"));
      expect(await store.getCounts("q")).toEqual({ A: 1, B: 1 });
      expect(await store.getCounts("q")).toEqual({ A: 1, B: 1 });
      expect(await store.getCounts("other")).toEqual({});
    });

    it("keeps wrong answers out of the correct counts and lets passes not use up the player's count", async () => {
      await store.recordAnswer(rec("q", P1, "W", "wrong"));
      expect(await store.recordAnswer(rec("q", P2, null, "none"))).toEqual({});
      await store.recordAnswer(rec("q", P2, "A"));
      expect(await store.recordAnswer(rec("q", P2, "A", "none"))).toEqual({ A: 1 });
    });

    it("never double counts concurrent submissions from one player", async () => {
      await Promise.all(Array.from({ length: 20 }, () => store.recordAnswer(rec("q", P1, "A"))));
      expect(await store.recordAnswer(rec("q", P2, null, "none"))).toEqual({ A: 1 });
    });

    it("enforces play order and returns stored results idempotently", async () => {
      expect(await store.claimDailyPlay(DATE, 1, rec("q1", P1, "A"))).toEqual({ status: "out-of-order", nextIndex: 0 });
      const first = await store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"));
      expect(first).toEqual({ status: "claimed", countsBefore: {}, previous: [] });
      // While play 0 is being graded, neither it nor play 1 can be claimed.
      expect(await store.claimDailyPlay(DATE, 0, rec("q0", P1, "B"))).toEqual({ status: "pending" });
      expect(await store.claimDailyPlay(DATE, 1, rec("q1", P1, "A"))).toEqual({ status: "out-of-order", nextIndex: 0 });

      const committed = await store.commitDailyPlay({ date: DATE, playerId: P1, playIndex: 0, result: result("q0", 7), finalTotalYards: null });
      expect(committed).toEqual({ result: result("q0", 7), stats: null });
      expect(await store.claimDailyPlay(DATE, 0, rec("q0", P1, "B"))).toEqual({ status: "answered", result: result("q0", 7) });

      const second = await store.claimDailyPlay(DATE, 1, rec("q1", P1, "A"));
      expect(second).toEqual({ status: "claimed", countsBefore: {}, previous: [result("q0", 7)] });
      // Counting happened exactly once for q0.
      expect(await store.recordAnswer(rec("q0", P2, null, "none"))).toEqual({ A: 1 });
    });

    it("lets a play abandoned mid-grading be claimed again after it goes stale, without recounting", async () => {
      await store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"));
      clock.now += PENDING_STALE_MS + 1;
      const again = await store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"));
      expect(again).toEqual({ status: "claimed", countsBefore: { A: 1 }, previous: [] });
    });

    it("lets only one of many simultaneous claims for a play through", async () => {
      const claims = await Promise.all(Array.from({ length: 10 }, () => store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"))));
      expect(claims.filter((c) => c.status === "claimed")).toHaveLength(1);
      expect(claims.filter((c) => c.status === "pending")).toHaveLength(9);
    });

    it("keeps the first stored result if a commit races", async () => {
      await store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"));
      await store.commitDailyPlay({ date: DATE, playerId: P1, playIndex: 0, result: result("q0", 5), finalTotalYards: null });
      const late = await store.commitDailyPlay({ date: DATE, playerId: P1, playIndex: 0, result: result("q0", 9), finalTotalYards: null });
      expect(late.result.yards).toBe(5);
    });

    it("records a finished drive in the day stats exactly once", async () => {
      const done = await playDrive(store, P1, [20, 20, 10, 0, 3]);
      expect(done.stats!.players).toBe(1);
      expect(done.stats!.totalYards).toBe(53);
      expect(done.stats!.byYards[53]).toBe(1);
      // A repeated final commit does not count the drive again.
      const again = await store.commitDailyPlay({ date: DATE, playerId: P1, playIndex: 4, result: result("q4", 3), finalTotalYards: 53 });
      expect(again.stats!.players).toBe(1);

      await playDrive(store, P2, [1, 1, 1, 1, 1]);
      const stats = await store.getDayStats(DATE);
      expect(stats.players).toBe(2);
      expect(stats.totalYards).toBe(58);
      expect(stats.byYards[5]).toBe(1);
      expect(stats.byYards).toHaveLength(MAX_DRIVE_YARDS + 1);
      expect(await store.getDayStats("2026-11-22")).toEqual({
        players: 0,
        totalYards: 0,
        byYards: new Array(MAX_DRIVE_YARDS + 1).fill(0),
      });
    });

    it("keeps a drive past 100 yards exactly (a Hail Mary is worth 80)", async () => {
      const done = await playDrive(store, P1, [80, 20, 20, 12, 1]);
      expect(done.stats!.totalYards).toBe(133);
      expect(done.stats!.byYards[133]).toBe(1);
      expect((await store.getDailyProgress(DATE, P1)).finishedYards).toBe(133);
    });

    it("reports progress for resume", async () => {
      expect(await store.getDailyProgress(DATE, P1)).toMatchObject({ results: [], finishedYards: null });
      await store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"));
      await store.commitDailyPlay({ date: DATE, playerId: P1, playIndex: 0, result: result("q0", 4), finalTotalYards: null });
      await store.claimDailyPlay(DATE, 1, rec("q1", P1, "A")); // pending: not reported
      const mid = await store.getDailyProgress(DATE, P1);
      expect(mid.results).toEqual([result("q0", 4)]);
      expect(mid.finishedYards).toBeNull();

      await playDrive(store, P2, [2, 2, 2, 2, 2]);
      const done = await store.getDailyProgress(DATE, P2);
      expect(done.results.map((r) => r?.yards)).toEqual([2, 2, 2, 2, 2]);
      expect(done.finishedYards).toBe(10);
      expect(done.stats.players).toBe(1);
    });
  });
}

contract("memory", async (clock) => new MemoryStore(() => clock.now));

describe.skipIf(!redisServerAvailable())("redis (via a local Upstash REST shim)", () => {
  let shim: RedisShim;
  beforeAll(async () => {
    shim = await startRedisShim();
  });
  afterAll(async () => {
    await shim?.stop();
  });

  contract("redis", async (clock) => {
    await shim.command("FLUSHALL");
    shim.setBroken(false);
    return new RedisStore({ url: shim.url, token: shim.token }, () => clock.now);
  });

  it("uses the documented key schema", async () => {
    await shim.command("FLUSHALL");
    const store = new RedisStore({ url: shim.url, token: shim.token });
    await store.recordAnswer(rec("td-from-qb:19596", P1, "W", "wrong"));
    await store.recordAnswer(rec("td-from-qb:19596", P2, "A"));
    await playDrive(store, P1, [1, 2, 3, 4, 5]);
    const keys = ((await shim.command("KEYS", "*")) as string[]).sort();
    expect(keys).toEqual(
      [
        "gl:v1:q:td-from-qb:19596:c",
        "gl:v1:q:td-from-qb:19596:w",
        `gl:v1:p:${P1}:seen`,
        `gl:v1:p:${P2}:seen`,
        ...[0, 1, 2, 3, 4].map((i) => `gl:v1:q:q${i}:c`),
        `gl:v1:d:${DATE}:p:${P1}`,
        `gl:v1:d:${DATE}:stats`,
      ].sort(),
    );
    expect(await shim.command("HGETALL", "gl:v1:q:td-from-qb:19596:w")).toEqual(["W", "1"]);
    expect(await shim.command("HGET", `gl:v1:d:${DATE}:p:${P1}`, "done")).toBe("15");
    expect(Number(await shim.command("TTL", `gl:v1:d:${DATE}:p:${P1}`))).toBeGreaterThan(0);
  });

  it("falls back to memory when Redis is unreachable", async () => {
    const store = new FallbackStore(new RedisStore({ url: shim.url, token: shim.token, timeoutMs: 500 }), new MemoryStore());
    shim.setBroken(true);
    const errors = console.error;
    console.error = () => {};
    try {
      expect(await store.recordAnswer(rec("q", P1, "A"))).toEqual({});
      expect(await store.recordAnswer(rec("q", P2, "A"))).toEqual({ A: 1 });
      expect((await store.claimDailyPlay(DATE, 0, rec("q0", P1, "A"))).status).toBe("claimed");
    } finally {
      console.error = errors;
      shim.setBroken(false);
    }
  });
});
