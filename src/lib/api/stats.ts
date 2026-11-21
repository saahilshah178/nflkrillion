/** GET /api/stats[?date=YYYY-MM-DD] (defaults to today) */
import { todayGameDate } from "../dates";
import { buildDayStatsResponse } from "../drive";
import { getStore } from "../store";
import { handle, json, requireGameDate } from "./http";

export function handleGetStats(request: Request): Promise<Response> {
  return handle(async () => {
    const params = new URL(request.url).searchParams;
    const today = todayGameDate();
    const date = requireGameDate(params.has("date") ? params.get("date") : today, today);
    const stats = await getStore().getDayStats(date);
    return json(buildDayStatsResponse(date, stats), 200, "public, max-age=0, s-maxage=30, stale-while-revalidate=60");
  });
}
