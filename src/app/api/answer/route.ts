import { handlePostAnswer } from "@/lib/api/answer";

/** Grade one play. See AnswerRequest / AnswerResponse. */
export async function POST(request: Request): Promise<Response> {
  return handlePostAnswer(request);
}
