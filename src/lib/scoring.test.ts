import { describe, expect, it } from "vitest";
import { HAIL_MARY_YARDS } from "./game";
import { buildReveal, computeStanding, gradeAnswer, isHailMary, selectDeepCuts, selectTop, type EntityLookup } from "./scoring";
import type { BankAnswer, BankQuestion } from "./types";

const names: Record<string, { name: string; fame: number }> = {
  A: { name: "Alpha", fame: 90 },
  B: { name: "Bravo", fame: 50 },
  C: { name: "Charlie", fame: 10 },
  W: { name: "Wrong Guy", fame: 40 },
};
const lookup: EntityLookup = {
  nameOf: (id) => names[id]?.name,
  fameOf: (id) => names[id]?.fame ?? 0,
};

function q(answers: BankAnswer[]): Pick<BankQuestion, "id" | "answers"> {
  return { id: "test:q", answers };
}

const ABC: BankAnswer[] = [
  ["A", 600_000, "a-detail"],
  ["B", 300_000, "b-detail"],
  ["C", 100_000, ""],
];

describe("computeStanding", () => {
  it("uses priors alone when nobody has played", () => {
    const s = computeStanding(ABC, {});
    expect(s.sampleSize).toBe(0);
    const [a, b, c] = s.entries;
    expect([a.share, b.share, c.share]).toEqual([0.6, 0.3, 0.1]);
    expect(a.rarity).toBe(0);
    expect(b.rarity).toBeCloseTo(0.6, 12);
    expect(c.rarity).toBeCloseTo(0.9, 12);
    // 1 + round(19 * r)
    expect([a.yards, b.yards, c.yards]).toEqual([1, 12, 18]);
  });

  it("lets real data dominate once many players have answered", () => {
    // N = 900, K = 100: share = (count + 100 * prior) / 1000
    const s = computeStanding(ABC, { C: 900 });
    const [a, b, c] = s.entries;
    expect(s.sampleSize).toBe(900);
    expect(a.share).toBeCloseTo(0.06, 12);
    expect(b.share).toBeCloseTo(0.03, 12);
    expect(c.share).toBeCloseTo(0.91, 12);
    expect(c.rarity).toBe(0);
    expect(a.rarity).toBeCloseTo(0.91, 12);
    expect(b.rarity).toBeCloseTo(0.97, 12);
    expect([a.yards, b.yards, c.yards]).toEqual([18, 19, 1]); // 1+round(17.29), 1+round(18.43), 1
  });

  it("treats exact ties as equally common (neither is strictly more common)", () => {
    const s = computeStanding(
      [
        ["A", 400_000, ""],
        ["B", 400_000, ""],
        ["C", 200_000, ""],
      ],
      {},
    );
    expect(s.byId.get("A")!.rarity).toBe(0);
    expect(s.byId.get("B")!.rarity).toBe(0);
    expect(s.byId.get("C")!.rarity).toBeCloseTo(0.8, 12);
    expect(s.byId.get("C")!.yards).toBe(16);
  });

  it("detects ties created by counts exactly (integer weights)", () => {
    // weight = count * 1e6 + 100 * ppm. A: 0 + 5e7; B: 25e6 + 2.5e7 = 5e7.
    const s = computeStanding(
      [
        ["A", 500_000, ""],
        ["B", 250_000, ""],
        ["C", 250_000, ""],
      ],
      { B: 25 },
    );
    const a = s.byId.get("A")!;
    const b = s.byId.get("B")!;
    const c = s.byId.get("C")!;
    expect(a.weight).toBe(b.weight);
    expect(a.rarity).toBe(0);
    expect(b.rarity).toBe(0);
    expect(a.share).toBeCloseTo(0.4, 12); // 5e7 / 125e6
    expect(c.share).toBeCloseTo(0.2, 12);
    expect(c.rarity).toBeCloseTo(0.8, 12);
  });

  it("ignores counts for ids outside the answer set, and junk counts", () => {
    const s = computeStanding(ABC, { Z: 1000, A: -5, B: Number.NaN, toString: 3 } as Record<string, number>);
    expect(s.sampleSize).toBe(0);
    expect(s.entries.map((e) => e.share)).toEqual([0.6, 0.3, 0.1]);
  });

  it("grades the first player to give a rare answer against priors, the second including the first", () => {
    const answers: BankAnswer[] = [
      ["A", 990_000, ""],
      ["B", 9_000, ""],
      ["C", 1_000, "rare"],
    ];
    const first = gradeAnswer({ question: q(answers), counts: {}, entityId: "C", lookup });
    expect(first.sampleSize).toBe(0);
    expect(first.share).toBeCloseTo(0.001, 12);
    expect(first.rarity).toBeCloseTo(0.999, 12);
    expect(first.yards).toBe(20);

    // After the first player's answer: N = 1, denominator 101e6.
    // weights A 99e6, B 0.9e6, C 1e6 + 0.1e6 = 1.1e6: C is now more common than B.
    const second = gradeAnswer({ question: q(answers), counts: { C: 1 }, entityId: "C", lookup });
    expect(second.sampleSize).toBe(1);
    expect(second.share).toBeCloseTo(1.1 / 101, 12);
    expect(second.rarity).toBeCloseTo(99 / 101, 12);
    expect(second.rarity).toBeLessThan(first.rarity);
    expect(second.yards).toBe(20); // 1 + round(18.62)

    const b = gradeAnswer({ question: q(answers), counts: { C: 1 }, entityId: "B", lookup });
    expect(b.rarity).toBeCloseTo(100.1 / 101, 12);
  });
});

describe("gradeAnswer", () => {
  it("returns a full result for a correct answer", () => {
    const r = gradeAnswer({ question: q(ABC), counts: {}, entityId: "B", lookup });
    expect(r).toMatchObject({
      questionId: "test:q",
      valid: true,
      outcome: "answered",
      yards: 12,
      tier: "chunk",
      answer: { id: "B", name: "Bravo", detail: "b-detail" },
      sampleSize: 0,
    });
    expect(r.share).toBeCloseTo(0.3, 12);
    expect(r.reveal.totalAnswers).toBe(3);
    expect(r.reveal.top.map((t) => t.id)).toEqual(["A", "B", "C"]);
  });

  it("scores wrong answers 0 with an empty detail", () => {
    const r = gradeAnswer({ question: q(ABC), counts: { A: 3 }, entityId: "W", lookup });
    expect(r).toMatchObject({
      valid: false,
      outcome: "answered",
      yards: 0,
      tier: "incomplete",
      answer: { id: "W", name: "Wrong Guy", detail: "" },
      share: 0,
      rarity: 0,
      sampleSize: 3,
    });
  });

  it("falls back to the id as the name for an entity outside the universe", () => {
    const r = gradeAnswer({ question: q(ABC), counts: {}, entityId: "nobody", lookup });
    expect(r.answer).toEqual({ id: "nobody", name: "nobody", detail: "" });
    expect(r.yards).toBe(0);
  });

  it("scores timeouts and passes 0 with no answer", () => {
    const t = gradeAnswer({ question: q(ABC), counts: {}, entityId: null, outcome: "timeout", lookup });
    expect(t).toMatchObject({ valid: false, outcome: "timeout", yards: 0, tier: "incomplete", answer: null });
    const p = gradeAnswer({ question: q(ABC), counts: {}, entityId: null, lookup });
    expect(p.outcome).toBe("pass");
  });

  it("is deterministic", () => {
    const a = gradeAnswer({ question: q(ABC), counts: { B: 7 }, entityId: "C", lookup });
    const b = gradeAnswer({ question: q(ABC), counts: { B: 7 }, entityId: "C", lookup });
    expect(a).toEqual(b);
  });
});

describe("Hail Mary", () => {
  const hm = (id: string | null): Pick<BankQuestion, "id" | "answers" | "hailMary"> => ({ ...q(ABC), hailMary: id });

  it("goes for a touchdown whatever its rarity, and says so", () => {
    const r = gradeAnswer({ question: hm("B"), counts: {}, entityId: "B", lookup });
    expect(r).toMatchObject({ valid: true, yards: HAIL_MARY_YARDS, tier: "hail-mary", hailMary: true });
    expect(r.answer).toEqual({ id: "B", name: "Bravo", detail: "b-detail" });
    // share and rarity are still the real ones
    expect(r.rarity).toBeCloseTo(0.6, 12);
  });

  it("leaves every other answer graded as usual and does not reveal which answer it is", () => {
    const r = gradeAnswer({ question: hm("B"), counts: {}, entityId: "C", lookup });
    expect(r).toMatchObject({ yards: 18, tier: "deep-shot" });
    expect(r.hailMary).toBeUndefined();
    const b = [...r.reveal.top, ...r.reveal.deepCuts].find((a) => a.id === "B");
    expect(b?.yards).toBe(12);
    expect(JSON.stringify(r)).not.toContain("hail");
  });

  it("needs a Hail Mary that is an accepted answer", () => {
    expect(isHailMary(hm("W"), "W")).toBe(false);
    expect(isHailMary(hm(null), "A")).toBe(false);
    expect(isHailMary(hm("A"), null)).toBe(false);
    expect(gradeAnswer({ question: hm(null), counts: {}, entityId: "A", lookup }).yards).toBe(1);
  });
});

describe("reveal", () => {
  // 20 answers: P00 most common ... P19 rarest, all prior-only.
  const many: BankAnswer[] = Array.from({ length: 20 }, (_, i) => [`P${String(i).padStart(2, "0")}`, 100_000 - i * 4_000, `d${i}`]);

  it("lists the five most common answers in order, ties broken by prior then bank order", () => {
    const s = computeStanding(many, { P10: 50 });
    expect(selectTop(s).map((e) => e.id)).toEqual(["P10", "P00", "P01", "P02", "P03"]);
  });

  it("picks deep cuts from the rarest pool, preferring a detail, then rarer yardage, then fame", () => {
    // Priors sum to 1e6. Commons tie at rarity 0. R2-R4 and R5 all earn 19 yards; R1 earns 20 but has no detail.
    const answers: BankAnswer[] = [
      ...Array.from({ length: 14 }, (_, i): BankAnswer => [`C${i}`, 66_000, `c${i}`]),
      ["R5", 40_000, "has detail"],
      ["R2", 11_000, "has detail"],
      ["R3", 11_000, "has detail"],
      ["R4", 11_000, "has detail"],
      ["R1", 3_000, ""],
    ];
    const fame: Record<string, number> = { R2: 5, R3: 70, R4: 30, R5: 99 };
    const s = computeStanding(answers, {});
    expect(["R1", "R2", "R5"].map((id) => s.byId.get(id)!.yards)).toEqual([20, 19, 19]);
    const top = selectTop(s);
    expect(top.map((e) => e.id)).toEqual(["C0", "C1", "C2", "C3", "C4"]);
    const cuts = selectDeepCuts(s, (id) => fame[id] ?? 0, new Set(top.map((e) => e.id)));
    expect(cuts.map((e) => e.id)).toEqual(["R5", "R3", "R4"]);
  });

  it("never repeats a top answer and handles tiny answer sets", () => {
    const s = computeStanding(ABC, {});
    const r = buildReveal(s, lookup);
    expect(r.top).toHaveLength(3);
    expect(r.deepCuts).toEqual([]);
    expect(r.top[0]).toEqual({ id: "A", name: "Alpha", detail: "a-detail", share: 0.6, yards: 1 });
  });

  it("includes shares and yards consistent with grading", () => {
    const s = computeStanding(many, { P00: 10, P19: 2 });
    const r = buildReveal(s, { nameOf: (id) => id.toLowerCase(), fameOf: () => 0 });
    for (const entry of [...r.top, ...r.deepCuts]) {
      const e = s.byId.get(entry.id)!;
      expect(entry.share).toBe(e.share);
      expect(entry.yards).toBe(e.yards);
      expect(entry.name).toBe(entry.id.toLowerCase());
    }
    expect(r.deepCuts).toHaveLength(3);
    expect(new Set([...r.top, ...r.deepCuts].map((e) => e.id)).size).toBe(8);
  });
});
