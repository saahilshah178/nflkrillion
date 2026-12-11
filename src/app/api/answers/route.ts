import { handleGetAnswers } from "@/lib/api/answers";

/** Every accepted answer of one of a day's plays, once the player's drive is over. See AnswerListResponse. */
export async function GET(request: Request): Promise<Response> {
  return handleGetAnswers(request);
}
