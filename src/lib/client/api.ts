/**
 * Typed client for the Go Long HTTP API.
 *
 * With NEXT_PUBLIC_MOCK_API=1 at build/dev time every call is served by an
 * in-browser mock (./mock-api) that grades against the fixture bank. The
 * check is on the inlined env value, so with the flag off the mock module
 * and its fixture data are never bundled.
 */
import type {
  AnswerRequest,
  AnswerResponse,
  DailyResponse,
  DayStatsResponse,
  PracticeResponse,
} from "../types";

export interface GoLongApi {
  daily(params: { date?: string; playerId: string }): Promise<DailyResponse>;
  answer(body: AnswerRequest): Promise<AnswerResponse>;
  practice(params: { exclude: string[] }): Promise<PracticeResponse>;
  dayStats(params: { date: string }): Promise<DayStatsResponse>;
}

export class ApiError extends Error {
  /** HTTP status, or 0 when the request never got a response (offline, timeout). */
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
  get offline(): boolean {
    return this.status === 0;
  }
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
    throw new ApiError(res.status, message);
  }
  if (body === null) throw new ApiError(res.status, "Empty response");
  return body as T;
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
};
