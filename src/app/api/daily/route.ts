import { handleGetDaily } from "@/lib/api/daily";

/** Today's (or a past date's) five prompts, plus this player's progress. See DailyResponse. */
export async function GET(request: Request): Promise<Response> {
  return handleGetDaily(request);
}
