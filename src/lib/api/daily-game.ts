/** Daily-game helpers shared by the handlers. */
import { getManifest, getQuestion, toPlayPrompt } from "../bank";
import { getDailyQuestionIds } from "../daily";
import { addDays } from "../dates";
import { GAME_EPOCH } from "../game";
import type { PlayPrompt } from "../types";

const promptCache = new Map<string, Promise<PlayPrompt[]>>();
const PROMPT_CACHE_LIMIT = 32;

/** The five prompts for a date (answers stripped). Cached per process. */
export function dailyPrompts(date: string): Promise<PlayPrompt[]> {
  const hit = promptCache.get(date);
  if (hit) return hit;
  const p = (async () => {
    const ids = await getDailyQuestionIds(date);
    const questions = await Promise.all(ids.map((id) => getQuestion(id)));
    return questions.map((q, i) => {
      if (!q) throw new Error(`daily question ${ids[i]} for ${date} is missing from the bank`);
      return toPlayPrompt(q);
    });
  })();
  if (promptCache.size >= PROMPT_CACHE_LIMIT) promptCache.delete(promptCache.keys().next().value as string);
  promptCache.set(date, p);
  p.catch(() => promptCache.delete(date));
  return p;
}

export function clearPromptCache(): void {
  promptCache.clear();
}

/** Below this many remaining questions the live-game block is skipped (tiny banks such as the fixtures). */
export const MIN_PRACTICE_POOL = 20;

/**
 * Questions in a daily game around today (yesterday, today, tomorrow). Practice
 * never serves or grades these, so practice cannot reveal a live game's answers.
 * Empty when blocking them would leave fewer than MIN_PRACTICE_POOL questions.
 */
export async function liveDailyQuestionIds(today: string): Promise<Set<string>> {
  const dates = [addDays(today, -1), today, addDays(today, 1)].filter((d) => d >= GAME_EPOCH);
  const [manifest, ...lists] = await Promise.all([getManifest(), ...dates.map((d) => getDailyQuestionIds(d))]);
  const live = new Set(lists.flat());
  return manifest.entries.length - live.size < MIN_PRACTICE_POOL ? new Set() : live;
}
