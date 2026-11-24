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
  MIN_CORRECT_CHARS,
  normalize,
  resolveEntry,
  search,
  searchMode,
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

    // One mask per question (a hash per entity), then answers resolve at the same speed.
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
    for (const q of ["tom brady", "mahomes", "fitzgerald", "johnsn", "patrick mah", "tmo brady"]) resolveEntry(big, q, mask);
    const perScoped = (performance.now() - t3) / 6;
    expect(mask.reduce((a, b) => a + b, 0)).toBeGreaterThanOrEqual(625);
    expect(masked).toBeLessThan(250);
    expect(perScoped).toBeLessThan(60);
  });
});

describe("resolving a typed answer", () => {
  const TD = "td-from-qb:19596"; // caught a touchdown pass from Tom Brady
  const mask = maskFor(pIndex, TD);
  const QB = "qb-starts:DAL"; // another question, to show corrections do not depend on the question
  const other = maskFor(pIndex, QB);

  it("builds a mask that marks exactly the question's answers", () => {
    const marked = pIndex.entities.filter((_, i) => mask[i]).map((e) => e.id);
    expect(new Set(marked)).toEqual(answerIds(TD));
    expect(mask.length).toBe(pIndex.entities.length);
  });

  it("accepts a name in full when it fits the question", () => {
    for (const q of ["Rob Gronkowski", "rob gronkowski", "  ROB   GRONKOWSKI ", "robgronkowski", "Gronk"]) {
      expect(resolveEntry(pIndex, q, mask), q).toMatchObject({ kind: "named", answer: { id: "27656", name: "Rob Gronkowski" } });
    }
    expect(resolveEntry(pIndex, "Julian Edelman", mask)).toMatchObject({ kind: "named", answer: { name: "Julian Edelman" } });
  });

  it("names it but gives no answer when it does not fit", () => {
    // Brady did not catch a touchdown pass from himself.
    const brady = resolveEntry(pIndex, "Tom Brady", mask);
    expect(brady).toEqual({ kind: "named", named: expect.objectContaining({ id: "19596", name: "Tom Brady" }), answer: null });
    expect(resolveEntry(pIndex, "TB12", mask)).toMatchObject({ kind: "named", named: { name: "Tom Brady" }, answer: null });
    // Without a mask every named entity counts; the server decides.
    expect(resolveEntry(pIndex, "Tom Brady")).toMatchObject({ kind: "named", answer: { id: "19596" } });
  });

  it("takes words that belong to one entity only as that entity", () => {
    expect(resolveEntry(pIndex, "Gronkowski", mask)).toMatchObject({ kind: "named", answer: { name: "Rob Gronkowski" } });
    expect(resolveEntry(pIndex, "mahomes", mask)).toMatchObject({ kind: "named", named: { name: "Patrick Mahomes" }, answer: null });
  });

  it("corrects shared last names to the best known, for the player to confirm", () => {
    expect(resolveEntry(pIndex, "Manning", mask)).toEqual({ kind: "corrected", text: "Peyton Manning" });
    expect(resolveEntry(pIndex, "brady", mask)).toEqual({ kind: "corrected", text: "Tom Brady" });
    // Confirming is then a name in full.
    expect(resolveEntry(pIndex, "Peyton Manning", mask)).toMatchObject({ kind: "named", answer: null });
  });

  it("fixes misspellings instead of judging them", () => {
    const fixes: [string, string][] = [
      ["Tom Brody", "Tom Brady"],
      ["Tmo Brady", "Tom Brady"],
      ["tom bradey", "Tom Brady"],
      ["gronkowsky", "Rob Gronkowski"],
      ["Rob Gronkowsky", "Rob Gronkowski"],
      ["roethlisburger", "Ben Roethlisberger"],
      ["Patrik Mahomes", "Patrick Mahomes"],
      ["Pat Mahomes", "Patrick Mahomes"],
      ["Tom Bra", "Tom Brady"],
      ["julian edleman", "Julian Edelman"],
    ];
    for (const [typed, fixed] of fixes) expect(resolveEntry(pIndex, typed, mask), typed).toEqual({ kind: "corrected", text: fixed });
  });

  it("never lets the question steer a correction", () => {
    for (const q of ["Tom Brody", "Manning", "gronkowsky", "Pat Mahomes", "kelce", "zzzzqqq", "Tom B", "jo"]) {
      const blind = resolveEntry(pIndex, q, null);
      expect(blind.kind, q).not.toBe("named");
      expect(resolveEntry(pIndex, q, mask), q).toEqual(blind);
      expect(resolveEntry(pIndex, q, other), q).toEqual(blind);
    }
  });

  it("does not guess from a few letters or from nothing known", () => {
    expect("tomb".length).toBeLessThan(MIN_CORRECT_CHARS);
    for (const q of ["", " ", "t", "jo", "Tom B", "zzzzqqq", "qwertyuiop asdf"]) {
      expect(resolveEntry(pIndex, q, mask), q).toEqual({ kind: "unknown" });
    }
  });

  it("picks the namesake that fits, and respects a suffix that was typed", () => {
    const both = pIndex.entities.map((e, i) => (e.name === "Adrian Peterson" ? i : -1)).filter((i) => i >= 0);
    expect(both.length).toBe(2);
    const [famous, lesser] = [...both].sort((a, b) => pIndex.entities[b].fame - pIndex.entities[a].fame);
    const only = (i: number) => {
      const m = new Uint8Array(pIndex.entities.length);
      m[i] = 1;
      return m;
    };
    expect(resolveEntry(pIndex, "Adrian Peterson")).toMatchObject({ answer: { id: pIndex.entities[famous].id } });
    expect(resolveEntry(pIndex, "Adrian Peterson", only(lesser))).toMatchObject({
      named: { id: pIndex.entities[famous].id },
      answer: { id: pIndex.entities[lesser].id },
    });
    expect(resolveEntry(pIndex, "Adrian Peterson", new Uint8Array(pIndex.entities.length))).toMatchObject({ kind: "named", answer: null });

    // "Marvin Harrison" is the father; with "Jr." it is the son and nobody else.
    expect(resolveEntry(pIndex, "Marvin Harrison")).toMatchObject({ kind: "named", answer: { name: "Marvin Harrison" } });
    expect(resolveEntry(pIndex, "marvin harrison jr")).toMatchObject({ kind: "named", answer: { name: "Marvin Harrison Jr." } });
    const senior = pIndex.entities.findIndex((e) => e.name === "Marvin Harrison");
    expect(resolveEntry(pIndex, "Marvin Harrison Jr.", only(senior))).toMatchObject({ kind: "named", answer: null });
    // A suffix the name always carries is optional.
    expect(resolveEntry(pIndex, "Odell Beckham")).toMatchObject({ kind: "named", answer: { name: "Odell Beckham Jr." } });
  });

  it("resolves teams by nickname, city or alternate name", () => {
    const SB = "sb-winners-since-1999";
    const tMask = maskFor(tIndex, SB);
    for (const q of ["Patriots", "new england", "Pats", "New England Patriots", "newenglandpatriots"]) {
      expect(resolveEntry(tIndex, q, tMask), q).toMatchObject({ kind: "named", answer: { id: "NE" } });
    }
    expect(resolveEntry(tIndex, "Jets", tMask)).toMatchObject({ kind: "named", named: { id: "NYJ" }, answer: null });
    // Two teams share the city: a correction to confirm, never a verdict.
    expect(resolveEntry(tIndex, "New York", tMask)).toMatchObject({ kind: "corrected" });
    expect(resolveEntry(tIndex, "Patroits", tMask)).toEqual({ kind: "corrected", text: "New England Patriots" });
    expect(resolveEntry(tIndex, "Dolphns", tMask)).toEqual({ kind: "corrected", text: "Miami Dolphins" });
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
    expect(search(sIndex, "2016")[0]).toMatchObject({ name: "2016", sub: "2016 season · Super Bowl LI" });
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

  it("ignores filler words and unpacks glued numbers", () => {
    expect(exactTokens("The 51st Super Bowl")).toEqual(["51"]);
    expect(exactTokens("Super Bowl II")).toEqual(["ii"]);
    expect(exactTokens("sb")).toEqual([]);
  });

  it("resolves a typed season or Super Bowl against the question, with no corrections", () => {
    const sMask = maskFor(sIndex, "sb-seasons:NE");
    expect(resolveEntry(sIndex, "2016", sMask)).toMatchObject({ kind: "named", answer: { id: "2016" } });
    expect(resolveEntry(sIndex, "the 2016 season", sMask)).toMatchObject({ kind: "named", answer: { id: "2016" } });
    expect(resolveEntry(sIndex, "2015", sMask)).toMatchObject({ kind: "named", named: { id: "2015", name: "2015" }, answer: null });
    for (const q of ["20", "201", "1850", "season", "2016 2017", ""]) expect(resolveEntry(sIndex, q, sMask), q).toEqual({ kind: "unknown" });

    const bMask = maskFor(bIndex, "sb-margin:3");
    for (const q of ["42", "XLII", "Super Bowl 42", "sb xlii", "2008"]) {
      expect(resolveEntry(bIndex, q, bMask), q).toMatchObject({ kind: "named", answer: { id: "sb-42" } });
    }
    expect(resolveEntry(bIndex, "Super Bowl XLVIII", bMask)).toMatchObject({ kind: "named", named: { name: "Super Bowl XLVIII" }, answer: null });
    for (const q of ["super bowl", "sb", "4", "x", "99"]) expect(resolveEntry(bIndex, q, bMask), q).toEqual({ kind: "unknown" });
  });
});
