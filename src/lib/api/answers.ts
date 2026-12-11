/**
 * GET /api/answers?questionId=...&date=YYYY-MM-DD&playerId=...   (a daily play)
 * GET /api/answers?questionId=...&mode=practice                  (a practice play)
 *
 * The full answer list of one question: every accepted answer with its share, yards and tier,
 * and the Hail Mary revealed. A daily play's list is served only to a player who has finished that
 * day's drive, so it never helps with a play still to come. A practice list is served for any
 * question practice may serve, never one of the live daily games (the same rule as practice).
 */
import { getEntities, getQuestion } from "../bank";
import { getDailyQuestionIds } from "../daily";
import { todayGameDate } from "../dates";
import { buildAnswerList, computeStanding, isHailMary } from "../scoring";
import { getStore } from "../store";
import { liveDailyQuestionIds } from "./daily-game";
import type { AnswerListResponse } from "../types";
import { handle, HttpError, isPlayerId, isQuestionId, json, requireGameDate } from "./http";

export function handleGetAnswers(request: Request): Promise<Response> {
  return handle(async () => {
    const params = new URL(request.url).searchParams;
    const today = todayGameDate();
    const questionId = params.get("questionId");
    const mode = params.get("mode") ?? "daily";
    if (!isQuestionId(questionId)) throw new HttpError(400, "questionId is not valid.");
    if (mode !== "daily" && mode !== "practice") throw new HttpError(400, 'mode must be "daily" or "practice".');
    const store = getStore();

    if (mode === "practice") {
      if ((await liveDailyQuestionIds(today)).has(questionId)) {
        throw new HttpError(403, "That question is in a current daily game. Play it there.");
      }
    } else {
      const playerId = params.get("playerId");
      if (!isPlayerId(playerId)) throw new HttpError(400, "playerId is not valid.");
      const date = requireGameDate(params.get("date"), today);
      const ids = await getDailyQuestionIds(date);
      if (!ids.includes(questionId)) throw new HttpError(400, `That question is not part of the ${date} game.`);
      const progress = await store.getDailyProgress(date, playerId);
      if (progress.finishedYards === null) throw new HttpError(403, "Finish the drive to see every answer.");
    }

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
