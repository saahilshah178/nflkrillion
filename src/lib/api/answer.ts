/** POST /api/answer */
import { findEntity, getEntities, getQuestion } from "../bank";
import { getDailyQuestionIds } from "../daily";
import { todayGameDate } from "../dates";
import { buildDriveSummary, totalYardsOf } from "../drive";
import { gradeAnswer, isAccepted, type EntityLookup } from "../scoring";
import { getStore, type CountKind } from "../store";
import type { AnswerRequest, AnswerResponse, BankQuestion } from "../types";
import { liveDailyQuestionIds } from "./daily-game";
import { handle, HttpError, isEntityId, isPlayerId, isQuestionId, json, readJsonBody, requireGameDate } from "./http";

interface ParsedAnswer {
  questionId: string;
  entityId: string | null;
  outcome: "timeout" | "pass";
  mode: "daily" | "practice";
  date: unknown;
  playerId: string;
}

/** Validate the body shape. `outcome` defaults to "pass" when entityId is null. */
export function parseAnswerRequest(body: unknown): ParsedAnswer {
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new HttpError(400, "Request body must be a JSON object.");
  const b = body as Partial<Record<keyof AnswerRequest, unknown>>;
  if (!isQuestionId(b.questionId)) throw new HttpError(400, "questionId is not valid.");
  if (b.entityId !== null && !isEntityId(b.entityId)) throw new HttpError(400, "entityId must be an entity id or null.");
  if (b.outcome !== undefined && b.outcome !== "timeout" && b.outcome !== "pass") {
    throw new HttpError(400, 'outcome must be "timeout" or "pass".');
  }
  if (b.mode !== "daily" && b.mode !== "practice") throw new HttpError(400, 'mode must be "daily" or "practice".');
  if (!isPlayerId(b.playerId)) throw new HttpError(400, "playerId is not valid.");
  if (b.mode === "daily" && b.date === undefined) throw new HttpError(400, "date is required for daily plays.");
  return {
    questionId: b.questionId,
    entityId: b.entityId,
    outcome: b.outcome === "timeout" ? "timeout" : "pass",
    mode: b.mode,
    date: b.date,
    playerId: b.playerId,
  };
}

async function loadQuestion(id: string): Promise<BankQuestion> {
  const q = await getQuestion(id);
  if (!q) throw new HttpError(404, "Unknown question.");
  return q;
}

/** Names for the reveal and the player's choice, plus how the answer should be counted. */
async function resolveAnswer(question: BankQuestion, entityId: string | null): Promise<{ lookup: EntityLookup; kind: CountKind }> {
  const entities = await getEntities(question.entityType);
  const chosen = entityId === null ? null : (entities.get(entityId) ?? (await findEntity(entityId, question.entityType)));
  const lookup: EntityLookup = {
    nameOf: (id) => entities.get(id)?.name ?? (id === entityId ? chosen?.name : undefined),
    fameOf: (id) => entities.get(id)?.fame ?? 0,
  };
  // Unknown ids are graded as wrong but never stored, so junk cannot pollute the counts.
  const kind: CountKind = isAccepted(question, entityId) ? "correct" : chosen ? "wrong" : "none";
  return { lookup, kind };
}

export function handlePostAnswer(request: Request): Promise<Response> {
  return handle(async () => {
    const req = parseAnswerRequest(await readJsonBody(request));
    const today = todayGameDate();
    const store = getStore();

    if (req.mode === "practice") {
      if ((await liveDailyQuestionIds(today)).has(req.questionId)) {
        throw new HttpError(403, "That question is in a current daily game. Play it there.");
      }
      const question = await loadQuestion(req.questionId);
      const { lookup, kind } = await resolveAnswer(question, req.entityId);
      const counts = await store.recordAnswer({ ...req, kind });
      const result = gradeAnswer({ question, counts, entityId: req.entityId, outcome: req.outcome, lookup });
      const body: AnswerResponse = { result };
      return json(body);
    }

    const date = requireGameDate(req.date, today);
    const ids = await getDailyQuestionIds(date);
    const playIndex = ids.indexOf(req.questionId);
    if (playIndex < 0) throw new HttpError(400, `That question is not part of the ${date} game.`);
    const lastIndex = ids.length - 1;
    const question = await loadQuestion(req.questionId);
    const { lookup, kind } = await resolveAnswer(question, req.entityId);

    const claim = await store.claimDailyPlay(date, playIndex, { ...req, kind });
    if (claim.status === "pending") throw new HttpError(409, "That play is still being graded. Try again in a moment.");
    if (claim.status === "out-of-order") throw new HttpError(409, `Answer play ${claim.nextIndex + 1} first.`);

    if (claim.status === "answered") {
      // Idempotent: a repeat submission gets the original result and current drive state.
      const progress = await store.getDailyProgress(date, req.playerId);
      const done = progress.finishedYards !== null;
      const body: AnswerResponse = {
        result: claim.result,
        daily: {
          playIndex,
          totalYards: done ? progress.finishedYards! : totalYardsOf(progress.results),
          done,
          summary: done ? buildDriveSummary(date, progress.finishedYards!, progress.stats) : null,
        },
      };
      return json(body);
    }

    const graded = gradeAnswer({
      question,
      counts: claim.countsBefore,
      entityId: req.entityId,
      outcome: req.outcome,
      lookup,
    });
    const isFinal = playIndex === lastIndex;
    const previousYards = totalYardsOf(claim.previous);
    const committed = await store.commitDailyPlay({
      date,
      playerId: req.playerId,
      playIndex,
      result: graded,
      finalTotalYards: isFinal ? previousYards + graded.yards : null,
    });
    const totalYards = previousYards + committed.result.yards;
    const body: AnswerResponse = {
      result: committed.result,
      daily: {
        playIndex,
        totalYards,
        done: isFinal,
        summary: isFinal && committed.stats ? buildDriveSummary(date, totalYards, committed.stats) : null,
      },
    };
    return json(body);
  });
}
