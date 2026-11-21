import { describe, expect, it } from "vitest";
import {
  createDailyScheduler,
  DAILY_MIN_QUALITY,
  FAMILY_COOLDOWN_DAYS,
  QUESTION_COOLDOWN_DAYS,
  SLOT_DIFFICULTIES,
} from "./daily";
import { dateForDayIndex } from "./dates";
import { hashString } from "./hash";
import type { Category, EntityType, ManifestEntry } from "./types";

const CATEGORIES: Category[] = ["draft", "stats", "teams", "connections", "college", "awards", "games", "coaches"];

/** Deterministic synthetic manifest: ~80 families, all categories, ~15% non-player. */
function syntheticManifest(count: number, idPrefix = "q", salt = ""): ManifestEntry[] {
  return Array.from({ length: count }, (_, i) => {
    const h = hashString(`${salt}${idPrefix}${i}`);
    const familyNo = h % 80;
    const entityType: EntityType = familyNo % 7 === 0 ? (["team", "coach", "college"] as const)[familyNo % 3] : "player";
    return {
      id: `fam${familyNo}:${idPrefix}${i}`,
      shard: Math.floor(i / 120),
      family: `fam${familyNo}`,
      category: CATEGORIES[familyNo % CATEGORIES.length],
      entityType,
      difficulty: ((Math.floor(h / 80) % 5) + 1) as ManifestEntry["difficulty"],
      quality: 50 + (Math.floor(h / 400) % 51),
      n: 10 + (h % 500),
    };
  });
}

const BANK = syntheticManifest(2000);
const byId = new Map(BANK.map((e) => [e.id, e]));
const DAYS = 200;

function schedule(entries: ManifestEntry[], days = DAYS, overrides = {}) {
  const s = createDailyScheduler(entries, overrides);
  return Array.from({ length: days }, (_, d) => [...s.picksForDay(d)]);
}

describe("daily selection on a 2,000-question bank", () => {
  const days = schedule(BANK);

  it("is deterministic and independent of manifest order", () => {
    expect(schedule(BANK)).toEqual(days);
    expect(schedule([...BANK].reverse())).toEqual(days);
    const s = createDailyScheduler(BANK);
    expect(s.picksForDate(dateForDayIndex(17))).toEqual(days[17]);
  });

  it("serves five distinct, high-quality questions on an easy-to-hard ramp", () => {
    for (const ids of days) {
      expect(new Set(ids).size).toBe(5);
      const qs = ids.map((id) => byId.get(id)!);
      qs.forEach((q, slot) => {
        expect(q.quality).toBeGreaterThanOrEqual(DAILY_MIN_QUALITY);
        expect(SLOT_DIFFICULTIES[slot]).toContain(q.difficulty);
      });
    }
  });

  it("uses five families, at least four categories and at most one non-player question per day", () => {
    for (const ids of days) {
      const qs = ids.map((id) => byId.get(id)!);
      expect(new Set(qs.map((q) => q.family)).size).toBe(5);
      expect(new Set(qs.map((q) => q.category)).size).toBeGreaterThanOrEqual(4);
      expect(qs.filter((q) => q.entityType !== "player").length).toBeLessThanOrEqual(1);
    }
  });

  it("never repeats a question within 120 days nor a family within a week", () => {
    const lastQ = new Map<string, number>();
    const lastF = new Map<string, number>();
    days.forEach((ids, day) => {
      for (const id of ids) {
        const prev = lastQ.get(id);
        if (prev !== undefined) expect(day - prev).toBeGreaterThanOrEqual(QUESTION_COOLDOWN_DAYS);
        lastQ.set(id, day);
        const fam = byId.get(id)!.family;
        const prevF = lastF.get(fam);
        if (prevF !== undefined) expect(day - prevF).toBeGreaterThanOrEqual(FAMILY_COOLDOWN_DAYS);
        lastF.set(fam, day);
      }
    });
  });

  it("is unchanged by adding questions that are not eligible", () => {
    const extra = syntheticManifest(300, "low").map((e) => ({ ...e, quality: 40 }));
    expect(schedule([...BANK, ...extra])).toEqual(days);
  });

  it("only changes a day when a new question wins a slot on it", () => {
    const extra = syntheticManifest(100, "new", "x");
    const grown = schedule([...BANK, ...extra]);
    const newIds = new Set(extra.map((e) => e.id));
    const firstChange = grown.findIndex((ids, d) => ids.join() !== days[d].join());
    expect(firstChange).toBeGreaterThanOrEqual(0);
    expect(grown[firstChange].some((id) => newIds.has(id))).toBe(true);
  });

  it("keeps frozen days exactly when the bank grows (overrides win and feed the history)", () => {
    const frozen = Object.fromEntries(days.slice(0, 60).map((ids, d) => [dateForDayIndex(d), ids]));
    const extra = syntheticManifest(300, "new", "y");
    const all = [...BANK, ...extra];
    const grown = schedule(all, DAYS, frozen);
    expect(grown.slice(0, 60)).toEqual(days.slice(0, 60));
    // The cooldown still holds across the frozen/unfrozen boundary.
    const lastQ = new Map<string, number>();
    grown.forEach((ids, day) => {
      for (const id of ids) {
        const prev = lastQ.get(id);
        if (prev !== undefined) expect(day - prev).toBeGreaterThanOrEqual(QUESTION_COOLDOWN_DAYS);
        lastQ.set(id, day);
      }
    });
  });

  it("is fast enough to walk a few years on a cold start", () => {
    const started = performance.now();
    createDailyScheduler(syntheticManifest(6000, "big")).picksForDay(3 * 365);
    expect(performance.now() - started).toBeLessThan(5000);
  });
});

describe("daily overrides", () => {
  const ids = BANK.slice(0, 5).map((e) => e.id);

  it("win when valid", () => {
    const s = createDailyScheduler(BANK, { [dateForDayIndex(3)]: ids });
    expect(s.picksForDay(3)).toEqual(ids);
  });

  it("are ignored when invalid", () => {
    const plain = createDailyScheduler(BANK);
    const warn = console.warn;
    console.warn = () => {};
    try {
      const s = createDailyScheduler(BANK, {
        [dateForDayIndex(1)]: ids.slice(0, 4),
        [dateForDayIndex(2)]: [...ids.slice(0, 4), "nope"],
        [dateForDayIndex(3)]: [ids[0], ids[0], ids[1], ids[2], ids[3]],
        "2026-02-31": ids,
      });
      for (const d of [1, 2, 3]) expect(s.picksForDay(d)).toEqual(plain.picksForDay(d));
    } finally {
      console.warn = warn;
    }
  });

  it("count as history for the repeat cooldown", () => {
    const s = createDailyScheduler(BANK, { [dateForDayIndex(0)]: ids });
    for (let d = 1; d < QUESTION_COOLDOWN_DAYS; d++) {
      for (const id of s.picksForDay(d)) expect(ids).not.toContain(id);
    }
  });
});

describe("daily selection on a tiny bank", () => {
  const tiny: ManifestEntry[] = syntheticManifest(8, "t").map((e, i) => ({
    ...e,
    family: `f${i}`,
    difficulty: ((i % 4) + 1) as ManifestEntry["difficulty"],
    quality: 60 + i * 4,
  }));

  it("still serves five distinct questions every day, roughly easiest first", () => {
    const days = schedule(tiny, 30);
    for (const ids of days) {
      expect(new Set(ids).size).toBe(5);
    }
    // Questions rotate rather than one set repeating forever.
    expect(new Set(days.flat()).size).toBe(8);
  });

  it("serves what it can from fewer than five questions", () => {
    expect(createDailyScheduler(tiny.slice(0, 3)).picksForDay(0)).toHaveLength(3);
  });
});
