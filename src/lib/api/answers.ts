/**
 * GET /api/answers?questionId=...&date=YYYY-MM-DD&playerId=...
 *
 * The full answer list of one of a day's plays: every accepted answer with its share, yards and
 * tier, and the Hail Mary revealed. Served only to a player who has finished that day's drive, so
 * it never helps with a play still to come.
 */
import { getEntities, getQuestion } from "../bank";
import { getDailyQuestionIds } from "../daily";
import { todayGameDate } from "../dates";
import { buildAnswerList, computeStanding, isHailMary } from "../scoring";
import { getStore } from "../store";
import type { AnswerListResponse } from "../types";
import { handle, HttpError, isPlayerId, isQuestionId, json, requireGameDate } from "./http";

export function handleGetAnswers(request: Request): Promise<Response> {
  return handle(async () => {
    const params = new URL(request.url).searchParams;
    const today = todayGameDate();
    const questionId = params.get("questionId");
    const playerId = params.get("playerId");
    if (!isQuestionId(questionId)) throw new HttpError(400, "questionId is not valid.");
    if (!isPlayerId(playerId)) throw new HttpError(400, "playerId is not valid.");
    const date = requireGameDate(params.get("date"), today);

    const ids = await getDailyQuestionIds(date);
    if (!ids.includes(questionId)) throw new HttpError(400, `That question is not part of the ${date} game.`);
    const store = getStore();
    const progress = await store.getDailyProgress(date, playerId);
    if (progress.finishedYards === null) throw new HttpError(403, "Finish the drive to see every answer.");

    const question = await getQuestion(questionId);
    if (!question) throw new HttpError(404, "Unknown question.");
    const [entities, counts] = await Promise.all([getEntities(question.entityType), store.getCounts(questionId)]);
    const standing = computeStanding(question.answers, counts);
    const lookup = { nameOf: (id: string) => entities.get(id)?.name, fameOf: (id: string) => entities.get(id)?.fame ?? 0 };
    const hm = question.hailMary ?? null;
    const body: AnswerListResponse = {
      questionId,
      sampleSize: standing.sampleSize,
      answers: buildAnswerList(standing, lookup),
      hailMary: hm !== null && isHailMary(question, hm) ? hm : null,
    };
    return json(body, 200, "private, max-age=60");
  });
}
