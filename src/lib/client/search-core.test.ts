import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { decodeAccept, encodeAccept } from "../accept";
import type { BankQuestion, BankShardFile, PlayerUniverseFile, SimpleUniverseFile } from "../types";
import {
  acceptMask,
  boundedDistance,
  buildIndex,
  entitiesFromFile,
  exactTokens,
  MAX_BLOCKED,
  normalize,
  queryReady,
  search,
  searchMode,
  searchScoped,
  tokenize,
  type SearchIndex,
} from "./search-core";

const fixture = (...parts: string[]) =>
  JSON.parse(readFileSync(join(__dirname, "../../../data/fixtures", ...parts), "utf8"));

const players = fixture("universe", "players.json") as PlayerUniverseFile;
const teams = fixture("universe", "teams.json") as SimpleUniverseFile;
const seasons = fixture("universe", "seasons.json") as SimpleUniverseFile;
const superbowls = fixture("universe", "superbowls.json") as SimpleUniverseFile;
const pIndex = (() => {
  const { entities, alts } = entitiesFromFile("player", players);
  return buildIndex(entities, alts);
})();
const tIndex = (() => {
  const { entities, alts } = entitiesFromFile("team", teams);
  return buildIndex(entities, alts);
})();
const sIndex = (() => {
  const { entities, alts } = entitiesFromFile("season", seasons);
  return buildIndex(entities, alts, searchMode("season"));
})();
const bIndex = (() => {
  const { entities, alts } = entitiesFromFile("superbowl", superbowls);
  return buildIndex(entities, alts, searchMode("superbowl"));
})();
const names = (q: string, index = pIndex) => search(index, q).map((s) => s.name);

const QUESTIONS = new Map<string, BankQuestion>(
  [0, 1].flatMap((n) => (fixture("bank", "shards", `${n}.json`) as BankShardFile).questions).map((q) => [q.id, q]),
);
/** The mask the browser builds for a fixture question from its prompt's accept filter. */
function maskFor(index: SearchIndex, questionId: string): Uint8Array {
  const q = QUESTIONS.get(questionId)!;
  const accept = encodeAccept(
    q.id,
    q.answers.map((a) => a[0]),
  );
  return acceptMask(index, q.id, decodeAccept(accept));
}
const answerIds = (questionId: string) => new Set(QUESTIONS.get(questionId)!.answers.map((a) => a[0]));

describe("normalize", () => {
  it("drops case, diacritics and punctuation", () => {
    expect(normalize("Le'Veon Bell")).toBe("leveon bell");
    expect(normalize("T.J. Watt")).toBe("tj watt");
    expect(normalize("Amon-Ra St. Brown")).toBe("amon ra st brown");
    expect(normalize("José Martínez")).toBe("jose martinez");
  });
  it("ignores generational suffixes", () => {
    expect(tokenize("Odell Beckham Jr.")).toEqual(["odell", "beckham"]);
    expect(tokenize("Deebo Samuel Sr.")).toEqual(["deebo", "samuel"]);
  });
});

describe("boundedDistance", () => {
  it("counts edits and transpositions", () => {
    expect(boundedDistance("gronkowsky", "gronkowski", 2)).toBe(1);
    expect(boundedDistance("bardy", "brady", 1)).toBe(1);
    expect(boundedDistance("abcdef", "uvwxyz", 2)).toBe(3);
  });
});

describe("search", () => {
  it("needs two characters", () => {
    expect(search(pIndex, "t")).toEqual([]);
    expect(search(pIndex, "to").length).toBeGreaterThan(0);
    expect(queryReady("prefix", "t")).toBe(false);
    expect(queryReady("prefix", " t  o ")).toBe(true);
    expect(queryReady("prefix", "''")).toBe(false);
  });
  it("caps suggestions at eight", () => {
    expect(search(pIndex, "jo").length).toBe(8);
  });
  it("matches first and last name prefixes, ranked by fame", () => {
    expect(names("brady")[0]).toBe("Tom Brady");
    expect(names("tom b")[0]).toBe("Tom Brady");
    expect(names("bra to")[0]).toBe("Tom Brady");
  });
  it("matches alternate names and reports them", () => {
    const gronk = search(pIndex, "gronk")[0];
    expect(gronk.name).toBe("Rob Gronkowski");
    expect(gronk.aka).toBe("Gronk");
    expect(names("all day")).toContain("Adrian Peterson");
  });
  it("tolerates typos on longer tokens", () => {
    expect(names("gronkowsky")[0]).toBe("Rob Gronkowski");
    expect(names("roethlisburger")[0]).toBe("Ben Roethlisberger");
  });
  it("is punctuation and suffix insensitive", () => {
    expect(names("tj watt")[0]).toBe("T.J. Watt");
    expect(names("leveon")[0]).toBe("Le'Veon Bell");
    expect(names("odell beckham jr")[0]).toBe("Odell Beckham Jr.");
    expect(names("amonra")[0]).toBe("Amon-Ra St. Brown");
  });
  it("finds teams by nickname, city and alternate name", () => {
    expect(names("pats", tIndex)[0]).toBe("New England Patriots");
    expect(names("niners", tIndex)[0]).toBe("San Francisco 49ers");
    expect(names("oakland", tIndex)[0]).toBe("Las Vegas Raiders");
    expect(names("new york", tIndex)).toEqual(expect.arrayContaining(["New York Giants", "New York Jets"]));
  });
  it("keeps same-name players apart with subtitles", () => {
    const smiths = search(pIndex, "alex smith").filter((s) => s.name === "Alex Smith");
    expect(smiths.length).toBeGreaterThan(1);
    expect(new Set(smiths.map((s) => s.sub)).size).toBe(smiths.length);
  });
  it("marks a suggestion that is exactly what was typed", () => {
    expect(search(pIndex, "tom brady")[0]).toMatchObject({ name: "Tom Brady", exact: true });
    expect(search(pIndex, "tombrady")[0]).toMatchObject({ name: "Tom Brady", exact: true });
    expect(search(pIndex, "gronk")[0]).toMatchObject({ name: "Rob Gronkowski", exact: true }); // an alternate name in full
    expect(search(pIndex, "tom b")[0].exact).toBeUndefined();
    expect(search(pIndex, "brady")[0].exact).toBeUndefined();
  });
  it("stays fast on a production-sized universe", () => {
    const rows = [] as PlayerUniverseFile["rows"];
    for (let i = 0; i < 25_000; i++) {
      const base = players.rows[i % players.rows.length];
      rows.push([`${base[0]}-${i}`, `${base[1]}${i % 7 ? "" : "son"}`, base[2], base[3], base[4], base[5], base[6]]);
    }
    const { entities, alts } = entitiesFromFile("player", { ...players, rows });
    const t0 = performance.now();
    const big = buildIndex(entities, alts);
    const built = performance.now() - t0;
    const t1 = performance.now();
    for (const q of ["ma", "mich", "fitzgerald", "johnsn", "patrick mah", "cal joh"]) search(big, q);
    const per = (performance.now() - t1) / 6;
    expect(built).toBeLessThan(1500);
    expect(per).toBeLessThan(60);

    // Scoping: one mask per question (a hash per entity), then filtered searches at the same speed.
    const keys = decodeAccept(
      encodeAccept(
        "q",
        entities.filter((_, i) => i % 40 === 0).map((e) => e.id),
      ),
    );
    const t2 = performance.now();
    const mask = acceptMask(big, "q", keys);
    const masked = performance.now() - t2;
    const t3 = performance.now();
    for (const q of ["ma", "mich", "fitzgerald", "johnsn", "patrick mah", "cal joh"]) searchScoped(big, q, mask);
    const perScoped = (performance.now() - t3) / 6;
    expect(mask.reduce((a, b) => a + b, 0)).toBeGreaterThanOrEqual(625);
    expect(masked).toBeLessThan(250);
    expect(perScoped).toBeLessThan(60);
  });
});

describe("search scoped to a question", () => {
  const TD = "td-from-qb:19596"; // caught a touchdown pass from Tom Brady
  const mask = maskFor(pIndex, TD);

  it("builds a mask that marks exactly the question's answers", () => {
    const marked = pIndex.entities.filter((_, i) => mask[i]).map((e) => e.id);
    expect(new Set(marked)).toEqual(answerIds(TD));
    expect(mask.length).toBe(pIndex.entities.length);
  });

  it("only suggests entities that fit", () => {
    const answers = answerIds(TD);
    for (const q of ["jo", "ch", "rob", "mo", "edel", "gronk"]) {
      const out = searchScoped(pIndex, q, mask);
      expect(out.results.every((s) => answers.has(s.id))).toBe(true);
    }
    expect(searchScoped(pIndex, "gronk", mask).results[0].name).toBe("Rob Gronkowski");
  });

  it("filters before the cut to eight, so famous names that do not fit cannot crowd out ones that do", () => {
    const answers = answerIds(TD);
    const all = searchScoped(pIndex, "jo", null, 10_000).results;
    const fitting = all.filter((s) => answers.has(s.id));
    const unscopedTop = search(pIndex, "jo");
    // The plain top eight miss answers that the scoped top eight contain.
    expect(unscopedTop.filter((s) => answers.has(s.id)).length).toBeLessThan(Math.min(8, fitting.length));
    const scoped = searchScoped(pIndex, "jo", mask);
    expect(scoped.results.map((s) => s.id)).toEqual(fitting.slice(0, 8).map((s) => s.id));
    expect(scoped.blockedCount).toBe(all.length - fitting.length);
  });

  it("reports the best matches that were left out", () => {
    // Brady did not catch a touchdown pass from himself.
    const exact = searchScoped(pIndex, "Tom Brady", mask);
    expect(exact.results).toEqual([]);
    expect(exact.blocked[0]).toMatchObject({ id: "19596", name: "Tom Brady" });
    expect(exact.blockedExact).toBe(true);
    expect(exact.blockedCount).toBeGreaterThanOrEqual(1);

    const partial = searchScoped(pIndex, "peyton", mask);
    expect(partial.results).toEqual([]);
    expect(partial.blocked[0].name).toBe("Peyton Manning");
    expect(partial.blockedExact).toBe(false);
    expect(partial.blocked.length).toBeLessThanOrEqual(MAX_BLOCKED);
    expect(partial.blockedCount).toBeGreaterThanOrEqual(partial.blocked.length);

    // Blocked matches keep their order: best match first, then fame.
    const many = searchScoped(pIndex, "manning", mask);
    expect(many.blocked.map((s) => s.name).slice(0, 2)).toEqual(["Peyton Manning", "Eli Manning"]);
    expect(many.blockedCount).toBeGreaterThan(many.blocked.length - 1);
  });

  it("says nothing is blocked when the text matches nobody, and nothing at all without a scope", () => {
    expect(searchScoped(pIndex, "zzzzqqq", mask)).toEqual({ results: [], blocked: [], blockedCount: 0, blockedExact: false });
    const open = searchScoped(pIndex, "Tom Brady");
    expect(open.results[0].name).toBe("Tom Brady");
    expect(open).toMatchObject({ blocked: [], blockedCount: 0, blockedExact: false });
    expect(searchScoped(pIndex, "t", mask).results).toEqual([]);
  });

  it("scopes teams the same way", () => {
    const SB = "sb-winners-since-1999";
    const tMask = maskFor(tIndex, SB);
    expect(searchScoped(tIndex, "new", tMask).results.map((s) => s.id).sort()).toEqual(["NE", "NO", "NYG"]);
    const jets = searchScoped(tIndex, "jets", tMask);
    expect(jets.results).toEqual([]);
    expect(jets.blocked.map((s) => s.id)).toEqual(["NYJ"]);
    expect(jets.blockedCount).toBe(1);
  });
});

describe("exact search (seasons and Super Bowls)", () => {
  const ids = (q: string, index: SearchIndex) => search(index, q).map((s) => s.id);

  it("uses exact mode for seasons and Super Bowls only", () => {
    expect(searchMode("season")).toBe("exact");
    expect(searchMode("superbowl")).toBe("exact");
    for (const t of ["player", "team", "coach", "college"] as const) expect(searchMode(t)).toBe("prefix");
    expect(sIndex.mode).toBe("exact");
    expect(pIndex.mode).toBe("prefix");
  });

  it("finds a season only by its full year", () => {
    expect(ids("2016", sIndex)).toEqual(["2016"]);
    expect(ids(" 2016 season ", sIndex)).toEqual(["2016"]);
    expect(ids("the 2016 season", sIndex)).toEqual(["2016"]);
    expect(search(sIndex, "2016")[0]).toMatchObject({ name: "2016", sub: "2016 season · Super Bowl LI", exact: true });
    for (const q of ["2", "20", "201", "20166", "season", "2016 2017", "2016-17", "li", ""]) expect(ids(q, sIndex)).toEqual([]);
  });

  it("finds a Super Bowl by roman numeral, number or the year it was played", () => {
    expect(ids("LI", bIndex)).toEqual(["sb-51"]);
    expect(ids("51", bIndex)).toEqual(["sb-51"]);
    expect(ids("super bowl li", bIndex)).toEqual(["sb-51"]);
    expect(ids("Super Bowl 51", bIndex)).toEqual(["sb-51"]);
    expect(ids("the 2017 super bowl", bIndex)).toEqual(["sb-51"]);
    expect(ids("sb li", bIndex)).toEqual(["sb-51"]);
    expect(ids("SB51", bIndex)).toEqual(["sb-51"]);
    expect(ids("superbowl 51", bIndex)).toEqual(["sb-51"]);
    expect(ids("51st Super Bowl", bIndex)).toEqual(["sb-51"]);
    expect(ids("50", bIndex)).toEqual(["sb-50"]);
    expect(ids("Super Bowl 50", bIndex)).toEqual(["sb-50"]);
    expect(ids("XXXIV", bIndex)).toEqual(["sb-34"]);
    expect(ids("lx", bIndex)).toEqual(["sb-60"]);
    // The match came from an alternate name: say which.
    expect(search(bIndex, "51")[0]).toMatchObject({ name: "Super Bowl LI", aka: "Super Bowl 51" });
    expect(search(bIndex, "LI")[0].aka).toBeUndefined();
  });

  it("has no prefixes, typos or enumeration", () => {
    for (const q of ["super bowl", "super", "sb", "bowl", "the super bowl", "l", "x", "xl ", "5", "20", "super bowl l"]) {
      const got = ids(q, bIndex);
      // "xl" is Super Bowl XL itself; nothing else may match.
      expect(got).toEqual(q.trim() === "xl" ? ["sb-40"] : []);
    }
    expect(ids("lii", bIndex)).toEqual(["sb-52"]);
    expect(ids("li lii", bIndex)).toEqual([]);
    expect(ids("51 52", bIndex)).toEqual([]);
  });

  it("keeps the low numerals that look like name suffixes or single letters", () => {
    const early: SimpleUniverseFile = {
      ...superbowls,
      rows: [
        ["sb-1", "Super Bowl I", "", 50, ["Super Bowl 1", "1967 Super Bowl"]],
        ["sb-2", "Super Bowl II", "", 50, ["Super Bowl 2", "1968 Super Bowl"]],
        ["sb-3", "Super Bowl III", "", 50, ["Super Bowl 3", "1969 Super Bowl"]],
        ["sb-4", "Super Bowl IV", "", 50, ["Super Bowl 4", "1970 Super Bowl"]],
        ["sb-5", "Super Bowl V", "", 50, ["Super Bowl 5", "1971 Super Bowl"]],
        ["sb-10", "Super Bowl X", "", 50, ["Super Bowl 10", "1976 Super Bowl"]],
        ["sb-50", "Super Bowl 50", "", 50, ["2016 Super Bowl"]],
        ["sb-51", "Super Bowl LI", "", 50, ["Super Bowl 51", "2017 Super Bowl"]],
      ],
    };
    const { entities, alts } = entitiesFromFile("superbowl", early);
    const index = buildIndex(entities, alts, "exact");
    const cases: [string, string][] = [
      ["I", "sb-1"],
      ["Super Bowl II", "sb-2"],
      ["super bowl iii", "sb-3"],
      ["IV", "sb-4"],
      ["Super Bowl V", "sb-5"],
      ["v", "sb-5"],
      ["X", "sb-10"],
      ["5", "sb-5"],
      ["1", "sb-1"],
      ["10", "sb-10"],
      ["50", "sb-50"],
      ["LI", "sb-51"],
      ["2016", "sb-50"],
    ];
    for (const [q, id] of cases) expect(ids(q, index), q).toEqual([id]);
    expect(ids("L", index)).toEqual([]); // 50 is written "50"
    expect(ids("vi", index)).toEqual([]);
  });

  it("is ready after one non-filler character", () => {
    expect(queryReady("exact", "X")).toBe(true);
    expect(queryReady("exact", "5")).toBe(true);
    expect(queryReady("exact", "super bowl x")).toBe(true);
    expect(queryReady("exact", "Super Bowl ")).toBe(false);
    expect(queryReady("exact", "the season")).toBe(false);
    expect(queryReady("exact", "")).toBe(false);
    expect(exactTokens("The 51st Super Bowl")).toEqual(["51"]);
    expect(exactTokens("Super Bowl II")).toEqual(["ii"]);
    expect(exactTokens("sb")).toEqual([]);
  });

  it("is scoped like any other search", () => {
    const sMask = maskFor(sIndex, "sb-seasons:NE");
    expect(searchScoped(sIndex, "2016", sMask).results.map((s) => s.id)).toEqual(["2016"]);
    const miss = searchScoped(sIndex, "2015", sMask);
    expect(miss.results).toEqual([]);
    expect(miss).toMatchObject({ blockedCount: 1, blockedExact: true });
    expect(miss.blocked[0]).toMatchObject({ id: "2015", name: "2015" });
    expect(searchScoped(sIndex, "1850", sMask)).toEqual({ results: [], blocked: [], blockedCount: 0, blockedExact: false });

    const bMask = maskFor(bIndex, "sb-margin:3");
    expect(searchScoped(bIndex, "42", bMask).results.map((s) => s.id)).toEqual(["sb-42"]);
    const blowout = searchScoped(bIndex, "Super Bowl XLVIII", bMask);
    expect(blowout.results).toEqual([]);
    expect(blowout.blocked[0].name).toBe("Super Bowl XLVIII");
    expect(blowout.blockedExact).toBe(true);
  });
});
