/** GET /api/daily[?date=YYYY-MM-DD][&playerId=...] */
import { todayGameDate } from "../dates";
import { buildDriveSummary } from "../drive";
import { gameNumberFor, PLAY_CLOCK_SECONDS } from "../game";
import { getStore } from "../store";
import type { DailyResponse } from "../types";
import { dailyPrompts } from "./daily-game";
import { handle, HttpError, isPlayerId, json, requireGameDate } from "./http";

export function handleGetDaily(request: Request): Promise<Response> {
  return handle(async () => {
    const params = new URL(request.url).searchParams;
    const today = todayGameDate();
    const date = params.has("date") ? requireGameDate(params.get("date"), today) : requireGameDate(today, today);
    const playerId = params.get("playerId");
    if (playerId !== null && !isPlayerId(playerId)) throw new HttpError(400, "playerId is not valid.");

    const plays = await dailyPrompts(date);
    let progress: DailyResponse["progress"] = [];
    let summary: DailyResponse["summary"] = null;
    if (playerId !== null) {
      const stored = await getStore().getDailyProgress(date, playerId);
      // A stored result stands for its play even when the day's question in that spot has been
      // replaced since (the result keeps its own questionId). The store has the play as answered,
      // so offering it again could only hand back the same result.
      progress = plays.map((_, i) => stored.results[i] ?? null);
      if (stored.finishedYards !== null) summary = buildDriveSummary(date, stored.finishedYards, stored.stats);
    }

    const body: DailyResponse = {
      date,
      number: gameNumberFor(date),
      plays,
      clockSeconds: PLAY_CLOCK_SECONDS,
      progress,
      summary,
    };
    return json(body);
  });
}
