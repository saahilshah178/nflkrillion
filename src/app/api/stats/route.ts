import { handleGetStats } from "@/lib/api/stats";

/** Finished-player stats for a date. See DayStatsResponse. */
export async function GET(request: Request): Promise<Response> {
  return handleGetStats(request);
}
