/**
 * Answer search: normalisation, indexing and ranking over one entity universe.
 *
 * Pure module (no DOM, no fetch) so it runs inside the search worker, on the
 * main thread as a fallback, and in unit tests.
 *
 * Matching is case-, diacritic- and punctuation-insensitive, works on token
 * prefixes of the display name and of every alternate name, ignores
 * generational suffixes (Jr., III) and tolerates small typos on longer
 * tokens. Ranking is match quality first, then fame.
 */
import type { EntityId, EntityType, PlayerUniverseFile, SimpleUniverseFile } from "../types";

export interface SearchEntity {
  id: EntityId;
  name: string;
  /** Subtitle shown under the name: "QB · 2000–2022", "AFC East", ... */
  sub: string;
  fame: number;
}

export interface Suggestion extends SearchEntity {
  /** Set when the match came from an alternate name ("Megatron"). */
  aka?: string;
}

export const MIN_QUERY_CHARS = 2;
export const MAX_SUGGESTIONS = 8;

const SUFFIXES = new Set(["jr", "sr", "ii", "iii", "iv", "v"]);

/** Lowercase, strip diacritics, drop apostrophes and dots, other punctuation becomes a space. */
export function normalize(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[’'`.]/g, "")
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

/** Tokens of a name or query, without generational suffixes (unless that is all there is). */
export function tokenize(text: string): string[] {
  const raw = normalize(text).split(" ").filter(Boolean);
  const kept = raw.filter((t, i) => !(i > 0 && SUFFIXES.has(t)));
  return kept.length ? kept : raw;
}

interface IndexedName {
  entity: number;
  tokens: string[];
  compact: string;
  /** 0 = display name, otherwise the alternate name's text. */
  alt: string | null;
}

export interface SearchIndex {
  entities: SearchEntity[];
  names: IndexedName[];
  /** Unique tokens, sorted, for prefix range lookups. */
  tokens: string[];
  /** token -> name indices containing it. */
  postings: Map<string, number[]>;
}

export function playerSub(pos: string, from: number, to: number): string {
  const start = from === 1974 ? "≤1974" : String(from);
  const span = from === to ? String(from) : `${start}–${to}`;
  return pos ? `${pos} · ${span}` : span;
}

export function entitiesFromFile(type: EntityType, file: PlayerUniverseFile | SimpleUniverseFile): {
  entities: SearchEntity[];
  alts: string[][];
} {
  const entities: SearchEntity[] = [];
  const alts: string[][] = [];
  if (type === "player") {
    for (const [id, name, pos, from, to, fame, alt] of (file as PlayerUniverseFile).rows) {
      entities.push({ id, name, sub: playerSub(pos, from, to), fame });
      alts.push(alt ?? []);
    }
  } else {
    for (const [id, name, sub, fame, alt] of (file as SimpleUniverseFile).rows) {
      entities.push({ id, name, sub, fame });
      alts.push(alt ?? []);
    }
  }
  return { entities, alts };
}

export function buildIndex(entities: SearchEntity[], alts: string[][]): SearchIndex {
  const names: IndexedName[] = [];
  const postings = new Map<string, number[]>();
  const add = (entity: number, text: string, alt: string | null) => {
    const tokens = tokenize(text);
    if (!tokens.length) return;
    const idx = names.length;
    names.push({ entity, tokens, compact: tokens.join(""), alt });
    for (const t of new Set(tokens)) {
      const list = postings.get(t);
      if (list) list.push(idx);
      else postings.set(t, [idx]);
    }
  };
  entities.forEach((e, i) => {
    add(i, e.name, null);
    for (const a of alts[i] ?? []) add(i, a, a);
  });
  const tokens = [...postings.keys()].sort();
  return { entities, names, tokens, postings };
}

/** First index in sorted `arr` whose value is >= `key`. */
function lowerBound(arr: string[], key: string): number {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid] < key) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Optimal string alignment distance, bailing out once it exceeds `max`. */
export function boundedDistance(a: string, b: string, max: number): number {
  const la = a.length;
  const lb = b.length;
  if (Math.abs(la - lb) > max) return max + 1;
  let prev2: number[] = [];
  let prev = Array.from({ length: lb + 1 }, (_, j) => j);
  for (let i = 1; i <= la; i++) {
    const cur = [i];
    let rowMin = i;
    for (let j = 1; j <= lb; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, prev2[j - 2] + 1);
      cur.push(v);
      if (v < rowMin) rowMin = v;
    }
    if (rowMin > max) return max + 1;
    prev2 = prev;
    prev = cur;
  }
  return prev[lb];
}

function maxTypos(len: number): number {
  if (len >= 8) return 2;
  if (len >= 4) return 1;
  return 0;
}

// Match strength of one query token against one name token.
const EXACT = 3;
const PREFIX = 2;
const FUZZY = 1;

/**
 * For one query token: map of name index -> best strength among that name's tokens.
 */
function matchToken(index: SearchIndex, q: string): Map<number, number> {
  const out = new Map<number, number>();
  const bump = (token: string, strength: number) => {
    for (const n of index.postings.get(token) ?? []) {
      if ((out.get(n) ?? 0) < strength) out.set(n, strength);
    }
  };
  const start = lowerBound(index.tokens, q);
  for (let i = start; i < index.tokens.length; i++) {
    const t = index.tokens[i];
    if (!t.startsWith(q)) break;
    bump(t, t === q ? EXACT : PREFIX);
  }
  const max = maxTypos(q.length);
  if (max > 0) {
    for (const t of index.tokens) {
      if (t.length < q.length - max) continue;
      if (t.startsWith(q)) continue;
      // Whole-token typo ("gronkowsky") or typo within a prefix still being typed ("fitzgeld").
      const whole = boundedDistance(q, t, max) <= max;
      const prefix = !whole && t.length > q.length && boundedDistance(q, t.slice(0, q.length), max) <= max;
      if (whole || prefix) bump(t, FUZZY);
    }
  }
  return out;
}

interface Scored {
  entity: number;
  score: number;
  aka: string | null;
}

export function search(index: SearchIndex, query: string, limit = MAX_SUGGESTIONS): Suggestion[] {
  const qTokens = tokenize(query);
  const qCompact = qTokens.join("");
  if (qCompact.length < MIN_QUERY_CHARS) return [];

  const perToken = qTokens.map((q) => matchToken(index, q));
  // Candidates: names matched by every query token.
  const [first, ...rest] = perToken;
  const byName = new Map<number, number>();
  for (const [n, s] of first) {
    let min = s;
    let sum = s;
    let ok = true;
    for (const m of rest) {
      const v = m.get(n);
      if (!v) {
        ok = false;
        break;
      }
      if (v < min) min = v;
      sum += v;
    }
    if (!ok) continue;
    const name = index.names[n];
    // Quality: weakest token dominates, then total strength, then an exact full-name bonus.
    let score = min * 100 + sum * 10;
    if (qTokens.length === name.tokens.length && qCompact === name.compact) score += 40;
    if (name.alt) score -= 3;
    byName.set(n, score);
  }

  // Run-together queries: "tombrady", "amonra".
  if (qCompact.length >= 4 && qTokens.length <= 2) {
    for (let n = 0; n < index.names.length; n++) {
      const name = index.names[n];
      if (name.tokens.length > 1 && name.compact.startsWith(qCompact) && !byName.has(n)) {
        byName.set(n, PREFIX * 100 + PREFIX * 10 + (name.compact === qCompact ? 40 : 0) - (name.alt ? 3 : 0));
      }
    }
  }

  const best = new Map<number, Scored>();
  for (const [n, score] of byName) {
    const name = index.names[n];
    const cur = best.get(name.entity);
    if (!cur || score > cur.score) best.set(name.entity, { entity: name.entity, score, aka: name.alt });
  }
  const ranked = [...best.values()].sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    const ea = index.entities[a.entity];
    const eb = index.entities[b.entity];
    if (eb.fame !== ea.fame) return eb.fame - ea.fame;
    return ea.name.localeCompare(eb.name);
  });
  return ranked.slice(0, limit).map((s) => {
    const e = index.entities[s.entity];
    return s.aka ? { ...e, aka: s.aka } : { ...e };
  });
}
