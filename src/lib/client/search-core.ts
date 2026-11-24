/**
 * Answer search: normalisation, indexing and ranking over one entity universe.
 *
 * Pure module (no DOM, no fetch) so it runs inside the search worker, on the
 * main thread as a fallback, and in unit tests.
 *
 * Two modes, by entity type (searchMode):
 *
 *  - "prefix" (players, teams, coaches, colleges): case-, diacritic- and
 *    punctuation-insensitive, works on token prefixes of the display name and
 *    of every alternate name, ignores generational suffixes (Jr., III) and
 *    tolerates small typos on longer tokens. Ranking is match quality first,
 *    then fame.
 *  - "exact" (seasons, Super Bowls): the query must name one entity by its
 *    number. Filler words ("super", "bowl", "season", ...) are ignored and what
 *    is left must be a single token equal to a key of the entity: a non-filler
 *    word of its name or of an alternate name ("2016"; "li", "51", "2017" for
 *    Super Bowl LI). No prefixes, no typo tolerance: typing "20" or "Super
 *    Bowl" lists nothing, so the box cannot be used to enumerate the answers.
 *
 * A search can be scoped to the entities that fit a question (acceptMask, built
 * from PlayPrompt.accept). Only those are suggested; the best matches that were
 * left out are reported separately, so the UI can say that a name the player
 * typed does not fit.
 */
import { answerKey, hasKey } from "../accept";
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
  /** Set when the query is exactly this entity's full name or one of its alternate names. */
  exact?: true;
}

/** What a search found, split by whether the match fits the question. */
export interface SearchOutcome {
  /** Suggestions that fit the question (every match when the search is not scoped), best first. */
  results: Suggestion[];
  /** The best matches that do not fit the question, best first, at most MAX_BLOCKED. */
  blocked: Suggestion[];
  /** How many matching entities do not fit the question. */
  blockedCount: number;
  /** The best blocked match is exactly what was typed: its full name or an alternate name. */
  blockedExact: boolean;
}

export type SearchMode = "prefix" | "exact";

/** Letters needed before a prefix search runs. Exact mode needs one non-filler token. */
export const MIN_QUERY_CHARS = 2;
export const MAX_SUGGESTIONS = 8;
export const MAX_BLOCKED = 3;

export function searchMode(type: EntityType): SearchMode {
  return type === "season" || type === "superbowl" ? "exact" : "prefix";
}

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

const EXACT_FILLERS = new Set(["super", "bowl", "superbowl", "sb", "season", "the", "year"]);

/**
 * Non-filler tokens of a name or query in exact mode. Unlike tokenize, nothing
 * is dropped as a generational suffix (Super Bowl II, III, IV and V are real
 * answers). Two spellings people type are unpacked: "sb51" / "superbowl51" and
 * ordinals ("51st").
 */
export function exactTokens(text: string): string[] {
  const out: string[] = [];
  for (let t of normalize(text).split(" ")) {
    if (!t || EXACT_FILLERS.has(t)) continue;
    const glued = /^(?:superbowl|sb)(.+)$/.exec(t);
    if (glued) t = glued[1];
    const ordinal = /^(\d+)(?:st|nd|rd|th)$/.exec(t);
    if (ordinal) t = ordinal[1];
    if (!EXACT_FILLERS.has(t)) out.push(t);
  }
  return out;
}

/** Whether a query is long enough to search; until then the UI shows its hint. */
export function queryReady(mode: SearchMode, query: string): boolean {
  if (mode === "exact") return exactTokens(query).length > 0;
  return tokenize(query).join("").length >= MIN_QUERY_CHARS;
}

interface IndexedName {
  entity: number;
  tokens: string[];
  compact: string;
  /** null = display name, otherwise the alternate name's text. */
  alt: string | null;
}

interface KeyHit {
  entity: number;
  /** null = the key comes from the display name, otherwise the alternate name's text. */
  alt: string | null;
}

export interface SearchIndex {
  mode: SearchMode;
  entities: SearchEntity[];
  names: IndexedName[];
  /** Unique tokens, sorted, for prefix range lookups. */
  tokens: string[];
  /** token -> name indices containing it. */
  postings: Map<string, number[]>;
  /** Exact mode: key token -> the entities it names. Empty in prefix mode. */
  keys: Map<string, KeyHit[]>;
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

function buildExactIndex(entities: SearchEntity[], alts: string[][]): SearchIndex {
  const keys = new Map<string, KeyHit[]>();
  const add = (entity: number, text: string, alt: string | null) => {
    for (const key of new Set(exactTokens(text))) {
      const hits = keys.get(key);
      if (!hits) keys.set(key, [{ entity, alt }]);
      else if (!hits.some((h) => h.entity === entity)) hits.push({ entity, alt });
    }
  };
  entities.forEach((e, i) => {
    add(i, e.name, null); // the display name first, so its keys are not reported as an alternate
    for (const a of alts[i] ?? []) add(i, a, a);
  });
  return { mode: "exact", entities, names: [], tokens: [], postings: new Map(), keys };
}

/** Index a universe. `mode` comes from searchMode(entity type). */
export function buildIndex(entities: SearchEntity[], alts: string[][], mode: SearchMode = "prefix"): SearchIndex {
  if (mode === "exact") return buildExactIndex(entities, alts);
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
  return { mode: "prefix", entities, names, tokens, postings, keys: new Map() };
}

/**
 * Which entities of an index fit a question: mask[i] is 1 when entity i passes
 * the question's accept filter (`keys` = decodeAccept(PlayPrompt.accept)). One
 * hash per entity, so build it once per question, not per keystroke.
 */
export function acceptMask(index: SearchIndex, questionId: string, keys: Uint32Array): Uint8Array {
  const mask = new Uint8Array(index.entities.length);
  for (let i = 0; i < mask.length; i++) {
    if (hasKey(keys, answerKey(questionId, index.entities[i].id))) mask[i] = 1;
  }
  return mask;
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
  /** The query is this name in full. */
  exact: boolean;
}

const nothing = (): SearchOutcome => ({ results: [], blocked: [], blockedCount: 0, blockedExact: false });

/** Best first: match quality, then fame, then name. */
function rank(index: SearchIndex, matches: Scored[]): Scored[] {
  return matches.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    const ea = index.entities[a.entity];
    const eb = index.entities[b.entity];
    if (eb.fame !== ea.fame) return eb.fame - ea.fame;
    return ea.name.localeCompare(eb.name);
  });
}

/** Split ranked matches into the ones that fit (cut to `limit`) and the ones that do not. */
function partition(index: SearchIndex, ranked: Scored[], allowed: Uint8Array | null, limit: number): SearchOutcome {
  const out = nothing();
  const suggestion = (s: Scored): Suggestion => {
    const out: Suggestion = { ...index.entities[s.entity] };
    if (s.aka) out.aka = s.aka;
    if (s.exact) out.exact = true;
    return out;
  };
  for (const s of ranked) {
    if (!allowed || allowed[s.entity]) {
      if (out.results.length < limit) out.results.push(suggestion(s));
      else if (!allowed) break; // not scoped: nothing left to count
      continue;
    }
    if (out.blockedCount === 0) out.blockedExact = s.exact;
    out.blockedCount++;
    if (out.blocked.length < MAX_BLOCKED) out.blocked.push(suggestion(s));
  }
  return out;
}

function searchExact(index: SearchIndex, query: string, allowed: Uint8Array | null, limit: number): SearchOutcome {
  const q = exactTokens(query);
  if (q.length !== 1) return nothing();
  const matches: Scored[] = (index.keys.get(q[0]) ?? []).map((h) => ({ entity: h.entity, score: 0, aka: h.alt, exact: true }));
  return partition(index, rank(index, matches), allowed, limit);
}

/** Suggestions for a query, best first, not scoped to a question. */
export function search(index: SearchIndex, query: string, limit = MAX_SUGGESTIONS): Suggestion[] {
  return searchScoped(index, query, null, limit).results;
}

/**
 * Search scoped to the entities that fit a question. `allowed` is an acceptMask
 * of this index; without one every match is a result. The filter applies before
 * the cut to `limit`, so an answer that fits is never crowded out by more famous
 * names that do not.
 */
export function searchScoped(
  index: SearchIndex,
  query: string,
  allowed: Uint8Array | null = null,
  limit = MAX_SUGGESTIONS,
): SearchOutcome {
  if (index.mode === "exact") return searchExact(index, query, allowed, limit);
  const qTokens = tokenize(query);
  const qCompact = qTokens.join("");
  if (qCompact.length < MIN_QUERY_CHARS) return nothing();

  const perToken = qTokens.map((q) => matchToken(index, q));
  // Candidates: names matched by every query token.
  const [first, ...rest] = perToken;
  const byName = new Map<number, number>();
  const exactNames = new Set<number>();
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
    if (qTokens.length === name.tokens.length && qCompact === name.compact) {
      score += 40;
      exactNames.add(n);
    }
    if (name.alt) score -= 3;
    byName.set(n, score);
  }

  // Run-together queries: "tombrady", "amonra".
  if (qCompact.length >= 4 && qTokens.length <= 2) {
    for (let n = 0; n < index.names.length; n++) {
      const name = index.names[n];
      if (name.tokens.length > 1 && name.compact.startsWith(qCompact) && !byName.has(n)) {
        const whole = name.compact === qCompact;
        byName.set(n, PREFIX * 100 + PREFIX * 10 + (whole ? 40 : 0) - (name.alt ? 3 : 0));
        if (whole) exactNames.add(n);
      }
    }
  }

  const best = new Map<number, Scored>();
  for (const [n, score] of byName) {
    const name = index.names[n];
    const cur = best.get(name.entity);
    if (!cur || score > cur.score) {
      best.set(name.entity, { entity: name.entity, score, aka: name.alt, exact: exactNames.has(n) });
    }
  }
  return partition(index, rank(index, [...best.values()]), allowed, limit);
}
