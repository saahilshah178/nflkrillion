/** GET /api/practice[?exclude=id,id][&category=...] */
import { getManifest, getQuestion, toPlayPrompt } from "../bank";
import { todayGameDate } from "../dates";
import { PLAY_CLOCK_SECONDS } from "../game";
import type { Category, EntityType, ManifestEntry, PracticeResponse } from "../types";
import { liveDailyQuestionIds } from "./daily-game";
import { handle, HttpError, isQuestionId, json } from "./http";

export const CATEGORIES: readonly Category[] = [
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
export const MAX_EXCLUDE = 500;

/** Higher quality is served more often: weight 1 + (quality - 40)^2 above 40. */
export function practiceWeight(quality: number): number {
  return 1 + Math.max(0, quality - 40) ** 2;
}

/** Weighted pick; `random` in [0, 1). */
export function pickWeighted(entries: readonly ManifestEntry[], random: number): ManifestEntry {
  const total = entries.reduce((s, e) => s + practiceWeight(e.quality), 0);
  let target = random * total;
  for (const e of entries) {
    target -= practiceWeight(e.quality);
    if (target < 0) return e;
  }
  return entries[entries.length - 1];
}

/**
 * Practice mixes the kinds of answer the way the daily game does: the answer type is drawn
 * first, by these shares among the types the pool has, then a question of that type by
 * quality. Left to quality alone, "name a player" would be most of practice simply because
 * most of the bank is.
 */
export const PRACTICE_TYPE_SHARE: Readonly<Record<EntityType, number>> = {
  player: 80,
  team: 10,
  superbowl: 4,
  coach: 4,
  college: 2,
};

/** Pick an answer type by share, then a question of that type by quality; both randoms in [0, 1). */
export function pickPractice(entries: readonly ManifestEntry[], randomType: number, randomQuestion: number): ManifestEntry {
  const byType = new Map<EntityType, ManifestEntry[]>();
  for (const e of entries) {
    const list = byType.get(e.entityType);
    if (list) list.push(e);
    else byType.set(e.entityType, [e]);
  }
  const types = [...byType.keys()].sort();
  const total = types.reduce((s, t) => s + PRACTICE_TYPE_SHARE[t], 0);
  let target = randomType * total;
  let chosen = types[types.length - 1];
  for (const t of types) {
    target -= PRACTICE_TYPE_SHARE[t];
    if (target < 0) {
      chosen = t;
      break;
    }
  }
  return pickWeighted(byType.get(chosen) ?? entries, randomQuestion);
}

function parseExclude(raw: string | null): Set<string> {
  const out = new Set<string>();
  if (!raw) return out;
  for (const id of raw.split(",")) {
    if (id === "") continue;
    if (!isQuestionId(id)) throw new HttpError(400, "exclude must be a comma-separated list of question ids.");
    out.add(id);
  }
  if (out.size > MAX_EXCLUDE) throw new HttpError(400, `exclude can list at most ${MAX_EXCLUDE} ids.`);
  return out;
}

export function handleGetPractice(request: Request): Promise<Response> {
  return handle(async () => {
    const params = new URL(request.url).searchParams;
    const exclude = parseExclude(params.get("exclude"));
    const category = params.get("category");
    if (category !== null && !CATEGORIES.includes(category as Category)) {
      throw new HttpError(400, `category must be one of ${CATEGORIES.join(", ")}.`);
    }

    const [manifest, live] = await Promise.all([getManifest(), liveDailyQuestionIds(todayGameDate())]);
    const pool = manifest.entries.filter((e) => !live.has(e.id) && (category === null || e.category === category));
    if (pool.length === 0) throw new HttpError(404, "No practice questions are available for that category.");
    const fresh = pool.filter((e) => !exclude.has(e.id));
    // When the player has seen everything, start over rather than fail.
    const entry = pickPractice(fresh.length > 0 ? fresh : pool, Math.random(), Math.random());
    const question = await getQuestion(entry.id);
    if (!question) throw new Error(`practice question ${entry.id} is missing from the bank`);

    const body: PracticeResponse = { play: toPlayPrompt(question), clockSeconds: PLAY_CLOCK_SECONDS };
    return json(body);
  });
}
