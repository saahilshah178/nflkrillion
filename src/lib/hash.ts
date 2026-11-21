/**
 * Small, fast, deterministic 32-bit hashes. Used to derive stable pseudo-random
 * orderings (daily selection) that depend only on stable ids, never on array
 * positions or process state.
 */

/** FNV-1a over the UTF-16 code units of a string, then avalanche-mixed. */
export function hashString(input: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return fmix32(h);
}

/** MurmurHash3 finaliser: a bijective 32-bit mix with good avalanche. */
export function fmix32(x: number): number {
  let h = x >>> 0;
  h ^= h >>> 16;
  h = Math.imul(h, 0x85ebca6b);
  h ^= h >>> 13;
  h = Math.imul(h, 0xc2b2ae35);
  h ^= h >>> 16;
  return h >>> 0;
}

/** Combine two 32-bit hashes into a well-mixed unsigned 32-bit value. */
export function mix2(a: number, b: number): number {
  return fmix32((Math.imul(a ^ 0x9e3779b9, 0xcc9e2d51) + fmix32(b)) | 0);
}
