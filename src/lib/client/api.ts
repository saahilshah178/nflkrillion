/**
 * Typed client for the Go Long HTTP API.
 *
 * With NEXT_PUBLIC_MOCK_API=1 at build/dev time every call is served by an
 * in-browser mock (./mock-api) that grades against the fixture bank. The
 * check is on the inlined env value, so with the flag off the mock module
 * and its fixture data are never bundled.
 */
import type {
  AnswerListResponse,
  AnswerRequest,
  AnswerResponse,
  DailyResponse,
  DayStatsResponse,
  NotApplicableError,
  PracticeResponse,
} from "../types";

export type AnswerListParams =
  | { questionId: string; mode: "daily"; date: string; playerId: string }
  | { questionId: string; mode: "practice" };

export interface GoLongApi {
  daily(params: { date?: string; playerId: string }): Promise<DailyResponse>;
  answer(body: AnswerRequest): Promise<AnswerResponse>;
  practice(params: { exclude: string[] }): Promise<PracticeResponse>;
  dayStats(params: { date: string }): Promise<DayStatsResponse>;
  /**
   * Every accepted answer of a question: one of a day's plays (date and playerId; refused with 403
   * until that player's drive is over) or, without them, a practice question.
   */
  answerList(params: AnswerListParams): Promise<AnswerListResponse>;
}

export class ApiError extends Error {
  /** HTTP status, or 0 when the request never got a response (offline, timeout). */
  readonly status: number;
  /** Machine-readable reason from the error body, when it has one. */
  readonly code?: NotApplicableError["code"];
  /** With code "not-applicable": the entity the server refused (null when it does not know the id). */
  readonly entity?: NotApplicableError["entity"];
  constructor(status: number, message: string, details?: Pick<NotApplicableError, "code" | "entity">) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = details?.code;
    this.entity = details?.entity;
  }
  get offline(): boolean {
    return this.status === 0;
  }
}

/** The refusal of an answer that does not fit the question: the play is still open. */
export function notApplicable(err: unknown): { name: string | null } | null {
  if (!(err instanceof ApiError) || err.code !== "not-applicable") return null;
  return { name: err.entity?.name ?? null };
}

/** A message fit to show a player. */
export function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.offline) return "Can't reach the stadium. Check your connection and try again.";
    if (err.status >= 500) return "The booth is having technical difficulties. Try again in a moment.";
    if (err.message.startsWith("Request failed") || err.message === "Empty response")
      return "Something went wrong on our end. Try again.";
    return err.message || "Something went wrong.";
  }
  return "Something went wrong.";
}

const TIMEOUT_MS = 15_000;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      signal: controller.signal,
      headers: { accept: "application/json", ...(init?.body ? { "content-type": "application/json" } : {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "offline");
  } finally {
    clearTimeout(timer);
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    // Non-JSON body (proxy error page, empty response).
  }
  if (!res.ok) {
    const message =
      body && typeof body === "object" && "error" in body && typeof body.error === "string"
        ? body.error
        : `Request failed (${res.status})`;
    throw new ApiError(res.status, message, refusal(body));
  }
  if (body === null) throw new ApiError(res.status, "Empty response");
  return body as T;
}

/** The code and entity of a NotApplicableError body; undefined for any other error body. */
function refusal(body: unknown): Pick<NotApplicableError, "code" | "entity"> | undefined {
  if (!body || typeof body !== "object" || !("code" in body) || body.code !== "not-applicable") return undefined;
  const entity = "entity" in body ? body.entity : null;
  const known =
    entity && typeof entity === "object" && "id" in entity && "name" in entity && typeof entity.id === "string" && typeof entity.name === "string"
      ? { id: entity.id, name: entity.name }
      : null;
  return { code: "not-applicable", entity: known };
}

const qs = (params: Record<string, string | undefined>) => {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) sp.set(k, v);
  const s = sp.toString();
  return s ? `?${s}` : "";
};

const httpApi: GoLongApi = {
  daily: ({ date, playerId }) => request<DailyResponse>(`/api/daily${qs({ date, playerId })}`),
  answer: (body) => request<AnswerResponse>("/api/answer", { method: "POST", body: JSON.stringify(body) }),
  practice: ({ exclude }) =>
    request<PracticeResponse>(`/api/practice${qs({ exclude: exclude.length ? exclude.join(",") : undefined })}`),
  dayStats: ({ date }) => request<DayStatsResponse>(`/api/stats${qs({ date })}`),
  answerList: (p) =>
    request<AnswerListResponse>(
      `/api/answers${p.mode === "daily" ? qs({ questionId: p.questionId, date: p.date, playerId: p.playerId }) : qs({ questionId: p.questionId, mode: "practice" })}`,
    ),
};

export const MOCK_API = process.env.NEXT_PUBLIC_MOCK_API === "1";

let impl: Promise<GoLongApi> | null = null;
function getApi(): Promise<GoLongApi> {
  if (!impl) {
    if (process.env.NEXT_PUBLIC_MOCK_API === "1") {
      impl = import("./mock-api").then((m) => m.mockApi);
    } else {
      impl = Promise.resolve(httpApi);
    }
  }
  return impl;
}

export const api: GoLongApi = {
  daily: async (p) => (await getApi()).daily(p),
  answer: async (b) => (await getApi()).answer(b),
  practice: async (p) => (await getApi()).practice(p),
  dayStats: async (p) => (await getApi()).dayStats(p),
  answerList: async (p) => (await getApi()).answerList(p),
};
