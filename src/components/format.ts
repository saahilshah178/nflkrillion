import type { Category } from "@/lib/types";

export const CATEGORY_LABEL: Record<Category, string> = {
  draft: "Draft",
  stats: "Stats",
  teams: "Rosters",
  connections: "Connections",
  college: "College",
  awards: "Awards",
  games: "Games",
  coaches: "Coaches",
  superbowl: "Super Bowl",
  careers: "Careers",
  names: "Name Game",
};

/** 0.021 -> "2.1%", 0.34 -> "34%", 0.0004 -> "<0.1%". */
export function pct(x: number): string {
  const v = x * 100;
  if (v > 0 && v < 0.1) return "<0.1%";
  if (v < 10) return `${v.toFixed(1).replace(/\.0$/, "")}%`;
  return `${Math.round(v)}%`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** "Saturday, November 21" for a YYYY-MM-DD game day. */
export function longDate(date: string): string {
  const d = new Date(`${date}T12:00:00Z`);
  return new Intl.DateTimeFormat("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" }).format(d);
}

export function shortDate(date: string): string {
  const d = new Date(`${date}T12:00:00Z`);
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" }).format(d);
}
