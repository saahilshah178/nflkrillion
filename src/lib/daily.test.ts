import { describe, expect, it } from "vitest";
import {
  DAILY_MIN_QUALITY,
  FAMILY_COOLDOWN_DAYS,
  FAMILY_GROUPS,
  GROUP_COOLDOWN_DAYS,
  MAX_OTHER_ANSWER_PLAYS,
  MAX_PER_ANSWER_TYPE,
  OPENER_EXCLUDED_GROUPS,
  OPENER_MIN_QUALITY,
  QUESTION_COOLDOWN_DAYS,
  SLOT_DIFFICULTIES,
  createDailyScheduler,
} from "./daily";
import { dateForDayIndex } from "./dates";
import { hashString } from "./hash";
import type { Category, EntityType, ManifestEntry } from "./types";

const CATEGORIES: Category[] = [
  "draft",
  "stats",
  "teams",
  "connections",
  "college",
  "awards",
  "games",
  "coaches",
  "superbowl",
  "careers",
  "names",
];
/** Answer type by family number: three quarters players (as in the real bank), the rest spread over the other kinds. */
const TYPES: EntityType[] = [
  "player",
  "team",
  "player",
  "player",
  "player",
  "coach",
  "player",
  "player",
  "superbowl",
  "player",
  "player",
  "team",
  "player",
  "player",
  "college",
  "player",
];

/** Deterministic synthetic manifest: ~80 families, all categories, every answer type. */
function syntheticManifest(count: number, idPrefix = "q", salt = ""): ManifestEntry[] {
  return Array.from({ length: count }, (_, i) => {
    const h = hashString(`${salt}${idPrefix}${i}`);
    const familyNo = h % 80;
    const entityType: EntityType = TYPES[familyNo % TYPES.length];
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

  it("uses five families, at least four categories and mostly player answers per day", () => {
    for (const ids of days) {
      const qs = ids.map((id) => byId.get(id)!);
      expect(new Set(qs.map((q) => q.family)).size).toBe(5);
      expect(new Set(qs.map((q) => q.category)).size).toBeGreaterThanOrEqual(4);
      const perType = new Map<string, number>();
      for (const q of qs) perType.set(q.entityType, (perType.get(q.entityType) ?? 0) + 1);
      for (const [type, n] of perType) expect(n).toBeLessThanOrEqual(MAX_PER_ANSWER_TYPE[type] ?? 1);
      // four "name a player" plays and one other kind of answer
      expect(perType.get("player") ?? 0).toBe(5 - MAX_OTHER_ANSWER_PLAYS);
      expect(perType.size).toBe(2);
    }
  });

  it("never repeats a question within the cooldown nor a family within a week", () => {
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
        [dateForDayIndex(3)]: [ids[0], ids[0], ids[1], ids[2], ids[3]],
        "2026-02-31": ids,
      });
      for (const d of [1, 2, 3]) expect(s.picksForDay(d)).toEqual(plain.picksForDay(d));
    } finally {
      console.warn = warn;
    }
  });

  it("keep their other plays when a pinned question has left the bank, and refill that spot", () => {
    const pinned = [ids[0], "gone:from-the-bank", ids[2], ids[3], "also:gone"];
    const s = createDailyScheduler(BANK, { [dateForDayIndex(2)]: pinned });
    const day = s.picksForDay(2);
    expect(day).toHaveLength(5);
    expect([day[0], day[2], day[3]]).toEqual([ids[0], ids[2], ids[3]]);
    const byId = new Map(BANK.map((e) => [e.id, e]));
    for (const id of [day[1], day[4]]) {
      expect(byId.has(id)).toBe(true);
      expect(ids).not.toContain(id);
    }
    expect(new Set(day).size).toBe(5);
    // the refilled plays respect the day's rules around the pinned ones: five different families
    expect(new Set(day.map((id) => byId.get(id)!.family)).size).toBe(5);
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

describe("family groups and the opening play", () => {
  // A bank where look-alike families (the "qb-defense" group) hold most of the eligible questions.
  const families = ["sacked-by", "sacked-qb", "threw-int-to", "intercepted-qb", "td-from-qb", "qb-started-for", "season-feat", "curated", "played-both", "coach-of", "first-round-team", "college-players"];
  const categories: Record<string, ManifestEntry["category"]> = {
    "sacked-by": "connections", "sacked-qb": "connections", "threw-int-to": "connections", "intercepted-qb": "connections",
    "td-from-qb": "connections", "qb-started-for": "games", "season-feat": "stats", curated: "awards",
    "played-both": "teams", "coach-of": "coaches", "first-round-team": "draft", "college-players": "college",
  };
  const bank: ManifestEntry[] = [];
  for (let i = 0; i < 1200; i++) {
    // Half the bank is the four "qb-defense" families, the rest is spread over eight others.
    const family = i % 2 === 0 ? families[(i / 2) % 4] : families[4 + (((i - 1) / 2) % 8)];
    bank.push({
      id: `${family}:${i}`,
      shard: 0,
      family,
      category: categories[family],
      entityType: family === "coach-of" ? "coach" : "player",
      difficulty: ((Math.floor(i / 16) % 4) + 1) as ManifestEntry["difficulty"],
      quality: 70 + ((i * 7) % 25),
      n: 40,
    });
  }
  const byId = new Map(bank.map((e) => [e.id, e]));
  const scheduler = createDailyScheduler(bank);
  const days = Array.from({ length: 120 }, (_, d) => scheduler.picksForDay(d).map((id) => byId.get(id)!));
  const group = (e: ManifestEntry) => FAMILY_GROUPS[e.family] ?? e.family;

  it("uses each group at most once a day", () => {
    for (const qs of days) expect(new Set(qs.map(group)).size).toBe(qs.length);
  });

  it("rests crowded groups between appearances", () => {
    let last = -Infinity;
    days.forEach((qs, day) => {
      if (!qs.some((q) => group(q) === "qb-defense")) return;
      expect(day - last).toBeGreaterThanOrEqual(GROUP_COOLDOWN_DAYS["qb-defense"]);
      last = day;
    });
    expect(last).toBeGreaterThan(0); // the group still gets played
  });

  it("opens every drive with a marquee question from an allowed group", () => {
    for (const [opener] of days) {
      expect(opener.quality).toBeGreaterThanOrEqual(OPENER_MIN_QUALITY);
      expect(OPENER_EXCLUDED_GROUPS.has(group(opener))).toBe(false);
    }
  });
});
