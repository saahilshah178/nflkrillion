import { handleGetPractice } from "@/lib/api/practice";

/** A random practice prompt, weighted toward higher quality. See PracticeResponse. */
export async function GET(request: Request): Promise<Response> {
  return handleGetPractice(request);
}
