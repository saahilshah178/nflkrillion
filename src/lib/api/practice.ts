/** GET /api/practice[?exclude=id,id][&category=...] */
import { getManifest, getQuestion, toPlayPrompt } from "../bank";
import { todayGameDate } from "../dates";
import { PLAY_CLOCK_SECONDS } from "../game";
import type { Category, ManifestEntry, PracticeResponse } from "../types";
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
    const entry = pickWeighted(fresh.length > 0 ? fresh : pool, Math.random());
    const question = await getQuestion(entry.id);
    if (!question) throw new Error(`practice question ${entry.id} is missing from the bank`);

    const body: PracticeResponse = { play: toPlayPrompt(question), clockSeconds: PLAY_CLOCK_SECONDS };
    return json(body);
  });
}
