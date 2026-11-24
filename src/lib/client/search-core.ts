/**
 * Typed answers: normalisation, indexing and matching over one entity universe.
 *
 * Pure module (no DOM, no fetch) so it runs inside the answer worker, on the
 * main thread as a fallback, and in unit tests.
 *
 * The player types an answer and presses Enter; nothing is suggested while
 * typing. resolveEntry decides what that text means, in this order:
 *
 *   1. "named"     The text names an entity: its full name or an alternate name
 *                  ("Tom Brady", "tombrady", "Megatron"), or words that belong
 *                  to exactly one entity ("Mahomes", "Patriots"). Only now is
 *                  the question consulted: `answer` is the named entity that
 *                  fits it, or null when none does (the box shakes).
 *   2. "corrected" The text is close to a known name (a typo, a first name cut
 *                  short, a last name several players share): `text` is the
 *                  best-known name it could be, to put back in the box for the
 *                  player to confirm with Enter. The correction never looks at
 *                  the question, so it says nothing about what fits.
 *   3. "unknown"   Nothing in the universe is close.
 *
 * Two matching modes, by entity type (searchMode):
 *
 *  - "prefix" (players, teams, coaches, colleges): case-, diacritic- and
 *    punctuation-insensitive, on the words of the display name and of every
 *    alternate name; generational suffixes (Jr., III) are optional; small typos
 *    on longer words are tolerated. Candidates rank by match quality, then fame.
 *  - "exact" (seasons, Super Bowls): the text must name one entity by its
 *    number. Filler words ("super", "bowl", "season", ...) are ignored and what
 *    is left must be a single token equal to a key of the entity: a non-filler
 *    word of its name or of an alternate name ("2016"; "li", "51", "2017" for
 *    Super Bowl LI). No prefixes, no corrections.
 *
 * Which entities fit a question comes from acceptMask (PlayPrompt.accept).
 */
import { answerKey, hasKey } from "../accept";
import type { EntityId, EntityType, PlayerUniverseFile, SimpleUniverseFile } from "../types";

export interface SearchEntity {
  id: EntityId;
  name: string;
  /** Subtitle shown with the name: "QB · 2000–2022", "AFC East", ... */
  sub: string;
  fame: number;
}

export interface Suggestion extends SearchEntity {
  /** Set when the match came from an alternate name ("Megatron"). */
  aka?: string;
}

/** What pressing Enter on a typed answer means (see the module comment). */
export type EntryOutcome =
  | {
      kind: "named";
      /** The best-known entity the text names. */
      named: SearchEntity;
      /** The named entity that fits the question, or null when none of them does. */
      answer: SearchEntity | null;
    }
  | { kind: "corrected"; text: string }
  | { kind: "unknown" };

export type SearchMode = "prefix" | "exact";

/** Shortest text (letters and digits) that can name anything in prefix mode. */
export const MIN_QUERY_CHARS = 2;
/** Shortest text that is corrected to a merely similar name; shorter text must be a whole word of a name. */
export const MIN_CORRECT_CHARS = 5;
export const MAX_SUGGESTIONS = 8;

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

interface IndexedName {
  entity: number;
  tokens: string[];
  compact: string;
  /** The whole name normalised, generational suffix included ("marvin harrison jr"). */
  norm: string;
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
  /** Prefix mode: a name's letters run together ("tombrady") -> name indices. */
  byCompact: Map<string, number[]>;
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
  return { mode: "exact", entities, names: [], tokens: [], postings: new Map(), byCompact: new Map(), keys };
}

/** Index a universe. `mode` comes from searchMode(entity type). */
export function buildIndex(entities: SearchEntity[], alts: string[][], mode: SearchMode = "prefix"): SearchIndex {
  if (mode === "exact") return buildExactIndex(entities, alts);
  const names: IndexedName[] = [];
  const postings = new Map<string, number[]>();
  const byCompact = new Map<string, number[]>();
  const add = (entity: number, text: string, alt: string | null) => {
    const tokens = tokenize(text);
    if (!tokens.length) return;
    const idx = names.length;
    const compact = tokens.join("");
    names.push({ entity, tokens, compact, norm: normalize(text), alt });
    for (const t of new Set(tokens)) {
      const list = postings.get(t);
      if (list) list.push(idx);
      else postings.set(t, [idx]);
    }
    const same = byCompact.get(compact);
    if (same) same.push(idx);
    else byCompact.set(compact, [idx]);
  };
  entities.forEach((e, i) => {
    add(i, e.name, null);
    for (const a of alts[i] ?? []) add(i, a, a);
  });
  const tokens = [...postings.keys()].sort();
  return { mode: "prefix", entities, names, tokens, postings, byCompact, keys: new Map() };
}

/**
 * Which entities of an index fit a question: mask[i] is 1 when entity i passes
 * the question's accept filter (`keys` = decodeAccept(PlayPrompt.accept)). One
 * hash per entity, so build it once per question, not per answer.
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
  if (len >= 12) return 3;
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

/** Every entity a prefix-mode query could mean (word prefixes and small typos included), best first. */
function rankedMatches(index: SearchIndex, qTokens: string[], qCompact: string): Scored[] {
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
  return rank(index, [...best.values()]);
}

/**
 * The entities a query could mean, best first: the matcher behind corrections.
 * Not scoped to any question.
 */
export function search(index: SearchIndex, query: string, limit = MAX_SUGGESTIONS): Suggestion[] {
  let ranked: Scored[];
  if (index.mode === "exact") {
    const q = exactTokens(query);
    if (q.length !== 1) return [];
    ranked = rank(index, (index.keys.get(q[0]) ?? []).map((h) => ({ entity: h.entity, score: 0, aka: h.alt })));
  } else {
    const qTokens = tokenize(query);
    const qCompact = qTokens.join("");
    if (qCompact.length < MIN_QUERY_CHARS) return [];
    ranked = rankedMatches(index, qTokens, qCompact);
  }
  return ranked.slice(0, limit).map((s) => {
    const e = index.entities[s.entity];
    return s.aka ? { ...e, aka: s.aka } : { ...e };
  });
}

const UNKNOWN: EntryOutcome = { kind: "unknown" };

/** Most famous first; ties by name, so the choice is stable. */
function byFame(index: SearchIndex, entities: Iterable<number>): number[] {
  return [...new Set(entities)].sort((a, b) => {
    const ea = index.entities[a];
    const eb = index.entities[b];
    return eb.fame - ea.fame || ea.name.localeCompare(eb.name);
  });
}

function named(index: SearchIndex, entities: number[], allowed: Uint8Array | null): EntryOutcome {
  const fits = entities.find((e) => !allowed || allowed[e]);
  return {
    kind: "named",
    named: index.entities[entities[0]],
    answer: fits === undefined ? null : index.entities[fits],
  };
}

/** Entities with a name in which every query word is a whole word ("patriots", "smith schuster"). */
function wholeWordMatches(index: SearchIndex, qTokens: string[]): number[] {
  let names: number[] | null = null;
  for (const t of new Set(qTokens)) {
    const hits: number[] = index.postings.get(t) ?? [];
    if (names === null) names = hits;
    else {
      const keep = new Set(hits);
      names = names.filter((n) => keep.has(n));
    }
    if (!names.length) return [];
  }
  return byFame(index, (names ?? []).map((n) => index.names[n].entity));
}

/** The name closest to the text as a whole ("tmo brady"), within the typo allowance; null when none is. */
function closestName(index: SearchIndex, qCompact: string): number | null {
  const max = maxTypos(qCompact.length);
  if (max === 0) return null;
  let best: number | null = null;
  let bestDistance = max + 1;
  for (const name of index.names) {
    const d = boundedDistance(qCompact, name.compact, max);
    if (d > max) continue;
    const better =
      d < bestDistance ||
      (d === bestDistance && best !== null && index.entities[name.entity].fame > index.entities[best].fame);
    if (best === null || better) {
      best = name.entity;
      bestDistance = d;
    }
  }
  return best;
}

/**
 * What a typed answer means when the player presses Enter (see the module
 * comment). `allowed` is the question's acceptMask over this index; without one
 * every named entity counts as fitting and the server decides.
 */
export function resolveEntry(index: SearchIndex, query: string, allowed: Uint8Array | null = null): EntryOutcome {
  if (index.mode === "exact") {
    const q = exactTokens(query);
    if (q.length !== 1) return UNKNOWN;
    const hits = byFame(index, (index.keys.get(q[0]) ?? []).map((h) => h.entity));
    return hits.length ? named(index, hits, allowed) : UNKNOWN;
  }

  const qTokens = tokenize(query);
  const qCompact = qTokens.join("");
  if (qCompact.length < MIN_QUERY_CHARS) return UNKNOWN;

  // 1. A name in full. Spelled with its suffix ("Marvin Harrison Jr.") it means that person
  //    only; otherwise everyone the letters spell, suffix or not, spaces or not.
  const full = index.byCompact.get(qCompact) ?? [];
  if (full.length) {
    const norm = normalize(query);
    const literal = full.filter((n) => index.names[n].norm === norm);
    return named(index, byFame(index, (literal.length ? literal : full).map((n) => index.names[n].entity)), allowed);
  }

  // 2. Whole words of a name. One entity: that is the answer given. Several ("Brady",
  //    "New York"): the best known, as a correction to confirm.
  const whole = wholeWordMatches(index, qTokens);
  if (whole.length === 1) return named(index, whole, allowed);
  if (whole.length > 1) return { kind: "corrected", text: index.entities[whole[0]].name };

  // 3. A near miss: a typo, or a word not finished.
  if (qCompact.length < MIN_CORRECT_CHARS) return UNKNOWN;
  const best = rankedMatches(index, qTokens, qCompact)[0]?.entity ?? closestName(index, qCompact);
  return best === null || best === undefined ? UNKNOWN : { kind: "corrected", text: index.entities[best].name };
}
