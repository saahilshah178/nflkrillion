import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { acceptKeys, answerKey, decodeAccept, encodeAccept, hasKey, isAcceptedKey } from "./accept";
import type { BankShardFile, PlayerUniverseFile } from "./types";

const fixture = <T>(...parts: string[]) =>
  JSON.parse(readFileSync(join(__dirname, "../../data/fixtures", ...parts), "utf8")) as T;

describe("answerKey", () => {
  it("is 32-bit FNV-1a of the question id, a newline and the entity id", () => {
    // Reference values from a separate FNV-1a implementation (offset 0x811c9dc5, prime 0x01000193).
    expect(answerKey("", "")).toBe(0x0f0c6cdd); // the single code unit "\n"
    expect(answerKey("foo", "bar")).toBe(0x66bde038);
    expect(answerKey("a", "b")).toBe(fnv("a\nb"));
    expect(answerKey("td-from-qb:19596", "27656")).toBe(fnv("td-from-qb:19596\n27656"));
  });
  it("is unsigned and depends on both ids", () => {
    const k = answerKey("q", "e");
    expect(Number.isInteger(k) && k >= 0 && k <= 0xffffffff).toBe(true);
    expect(answerKey("q2", "e")).not.toBe(k);
    expect(answerKey("q", "e2")).not.toBe(k);
    // The separator keeps ("ab", "c") and ("a", "bc") apart.
    expect(answerKey("ab", "c")).not.toBe(answerKey("a", "bc"));
  });
});

/** Independent FNV-1a, with BigInt arithmetic. */
function fnv(text: string): number {
  const prime = BigInt(0x01000193);
  const mask = BigInt(0xffffffff);
  let h = BigInt(0x811c9dc5);
  for (let i = 0; i < text.length; i++) {
    h ^= BigInt(text.charCodeAt(i));
    h = (h * prime) & mask;
  }
  return Number(h);
}

describe("accept filter", () => {
  it("round-trips sorted, distinct keys", () => {
    const ids = ["NE", "KC", "NE", "DAL", "sb-51", "2016", "x-jim-brown"];
    const keys = decodeAccept(encodeAccept("q:1", ids));
    expect(keys).toBeInstanceOf(Uint32Array);
    expect(keys.length).toBe(6);
    expect(Array.from(keys)).toEqual(Array.from(acceptKeys("q:1", ids)));
    expect(Array.from(keys)).toEqual([...new Set(ids)].map((id) => answerKey("q:1", id)).sort((a, b) => a - b));
    for (const id of ids) expect(isAcceptedKey(keys, "q:1", id)).toBe(true);
    expect(isAcceptedKey(keys, "q:1", "PHI")).toBe(false);
    // Salted with the question: the same entity under another question does not pass.
    expect(isAcceptedKey(keys, "q:2", "NE")).toBe(false);
  });

  it("is plain base64 of little-endian 32-bit words", () => {
    const text = encodeAccept("q", ["a"]);
    const key = answerKey("q", "a");
    const bytes = Buffer.from(text, "base64");
    expect(text).toMatch(/^[A-Za-z0-9+/]+=*$/);
    expect(bytes.length).toBe(4);
    expect(bytes.readUInt32LE(0)).toBe(key);
    expect(encodeAccept("q", [])).toBe("");
    expect(decodeAccept("").length).toBe(0);
  });

  it("handles keys above 2^31 and large answer sets", () => {
    const ids = Array.from({ length: 5000 }, (_, i) => `p${i}`);
    const keys = decodeAccept(encodeAccept("big", ids));
    expect(keys.some((k) => k > 0x7fffffff)).toBe(true);
    for (let i = 1; i < keys.length; i++) expect(keys[i]).toBeGreaterThan(keys[i - 1]);
    expect(ids.every((id) => hasKey(keys, answerKey("big", id)))).toBe(true);
    expect(hasKey(new Uint32Array(0), 1)).toBe(false);
  });

  it("rejects text that is not a filter, and sorts a filter that was not", () => {
    expect(() => decodeAccept("AAAAAAA=")).toThrow(); // 5 bytes
    const unsorted = Buffer.alloc(8);
    unsorted.writeUInt32LE(9, 0);
    unsorted.writeUInt32LE(3, 4);
    expect(Array.from(decodeAccept(unsorted.toString("base64")))).toEqual([3, 9]);
  });

  it("lets exactly the answers of each fixture question through the player universe", () => {
    const players = fixture<PlayerUniverseFile>("universe", "players.json").rows.map((r) => r[0]);
    for (const n of [0, 1]) {
      for (const q of fixture<BankShardFile>("bank", "shards", `${n}.json`).questions) {
        if (q.entityType !== "player") continue;
        const answers = new Set(q.answers.map((a) => a[0]));
        const keys = decodeAccept(encodeAccept(q.id, answers));
        const passing = players.filter((id) => isAcceptedKey(keys, q.id, id));
        expect(new Set(passing)).toEqual(answers);
      }
    }
  });
});
