/** HTTP plumbing shared by the route handlers: errors, JSON, validation. */
import { unstable_rethrow } from "next/navigation";
import { isStrictDate } from "../dates";
import { GAME_EPOCH } from "../game";
import type { ApiError } from "../types";

export class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** Extra fields of the error body (ApiError.code and what goes with it). */
    readonly extra?: Omit<ApiError, "error"> & Record<string, unknown>,
  ) {
    super(message);
  }
}

const NO_STORE = "no-store";

export function json(body: unknown, status = 200, cacheControl = NO_STORE): Response {
  return Response.json(body, { status, headers: { "Cache-Control": cacheControl } });
}

export function errorResponse(status: number, message: string, extra?: HttpError["extra"]): Response {
  const body: ApiError = { ...extra, error: message };
  return json(body, status);
}

/** Run a handler; HttpErrors become ApiError responses, anything else a logged 500. */
export async function handle(run: () => Promise<Response>): Promise<Response> {
  try {
    return await run();
  } catch (err) {
    // Next.js control flow (e.g. bailing out of build-time prerendering) must propagate.
    unstable_rethrow(err);
    if (err instanceof HttpError) return errorResponse(err.status, err.message, err.extra);
    console.error("[api] unexpected error:", err);
    return errorResponse(500, "Something went wrong. Please try again.");
  }
}

export const MAX_BODY_BYTES = 2048;

/** Read and parse a small JSON body, enforcing a byte limit without buffering more than it. */
export async function readJsonBody(request: Request, maxBytes = MAX_BODY_BYTES): Promise<unknown> {
  const declared = Number(request.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > maxBytes) throw new HttpError(413, "Request body too large.");
  if (!request.body) throw new HttpError(400, "Request body must be JSON.");
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > maxBytes) {
      await reader.cancel().catch(() => {});
      throw new HttpError(413, "Request body too large.");
    }
    chunks.push(value);
  }
  const text = new TextDecoder().decode(Buffer.concat(chunks));
  try {
    return JSON.parse(text);
  } catch {
    throw new HttpError(400, "Request body must be JSON.");
  }
}

/** Anonymous browser-generated id: a UUID, or any similar token of 8-64 letters, digits and dashes. */
const PLAYER_ID_RE = /^[A-Za-z0-9-]{8,64}$/;
const QUESTION_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const ENTITY_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:'-]{0,63}$/;

export const isPlayerId = (v: unknown): v is string => typeof v === "string" && PLAYER_ID_RE.test(v);
export const isQuestionId = (v: unknown): v is string => typeof v === "string" && QUESTION_ID_RE.test(v);
export const isEntityId = (v: unknown): v is string => typeof v === "string" && ENTITY_ID_RE.test(v);

/**
 * Validate a requested game date: 400 if malformed, 404 before the first game,
 * 403 if it is after today's game day (no peeking at future games).
 */
export function requireGameDate(value: unknown, today: string): string {
  if (!isStrictDate(value)) throw new HttpError(400, "date must be a valid YYYY-MM-DD date.");
  if (value < GAME_EPOCH) throw new HttpError(404, `There is no game before ${GAME_EPOCH}.`);
  if (value > today) throw new HttpError(403, "That game has not been played yet.");
  return value;
}
