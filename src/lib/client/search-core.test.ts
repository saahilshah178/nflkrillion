import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { PlayerUniverseFile, SimpleUniverseFile } from "../types";
import { boundedDistance, buildIndex, entitiesFromFile, normalize, search, tokenize } from "./search-core";

const fixture = (name: string) =>
  JSON.parse(readFileSync(join(__dirname, "../../../data/fixtures/universe", name), "utf8"));

const players = fixture("players.json") as PlayerUniverseFile;
const teams = fixture("teams.json") as SimpleUniverseFile;
const pIndex = (() => {
  const { entities, alts } = entitiesFromFile("player", players);
  return buildIndex(entities, alts);
})();
const tIndex = (() => {
  const { entities, alts } = entitiesFromFile("team", teams);
  return buildIndex(entities, alts);
})();
const names = (q: string, index = pIndex) => search(index, q).map((s) => s.name);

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
  });
});
