import { driveResultForYards, GAME_NAME, tierInfo } from "../game";
import type { TierKey } from "../types";

/** Spoiler-free share card: name, game number, yards, result, one square per play, URL. */
export function shareText(opts: { number: number; totalYards: number; tiers: TierKey[]; url: string }): string {
  const result = driveResultForYards(opts.totalYards);
  const squares = opts.tiers.map((t) => tierInfo(t).emoji).join("");
  const td = result.key === "touchdown" ? " 🏈" : "";
  return `${GAME_NAME} #${opts.number}\n${opts.totalYards} yds · ${result.label}${td}\n${squares}\n${opts.url}`;
}

export type ShareOutcome = "shared" | "copied" | "cancelled" | "failed";

export async function shareOrCopy(text: string): Promise<ShareOutcome> {
  const coarse = typeof window !== "undefined" && window.matchMedia("(pointer: coarse)").matches;
  if (coarse && typeof navigator.share === "function") {
    try {
      await navigator.share({ text });
      return "shared";
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return "cancelled";
      // Fall through to the clipboard.
    }
  }
  try {
    await navigator.clipboard.writeText(text);
    return "copied";
  } catch {
    // Older browsers / insecure contexts.
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok ? "copied" : "failed";
    } catch {
      return "failed";
    }
  }
}

/** Milliseconds until the next game day starts (midnight America/New_York). */
export function msUntilNextGame(now: Date, gameDateFor: (d: Date) => string): number {
  const today = gameDateFor(now);
  // Walk forward in coarse steps, then refine: robust across DST changes.
  let lo = now.getTime();
  let hi = lo + 26 * 3600_000;
  while (gameDateFor(new Date(hi)) === today) hi += 3600_000;
  while (hi - lo > 1000) {
    const mid = Math.floor((lo + hi) / 2);
    if (gameDateFor(new Date(mid)) === today) lo = mid;
    else hi = mid;
  }
  return hi - now.getTime();
}
