"use client";

import { useState } from "react";
import { computeStats } from "@/lib/client/stats";
import { loadHistory } from "@/lib/client/storage";
import { gameDateFor, tierInfo } from "@/lib/game";
import { TIER_COLOR } from "./Field";
import { shortDate } from "./format";
import { ButtonLink, Card } from "./ui";

export function StatsView() {
  const [stats] = useState(() => computeStats(loadHistory(), gameDateFor()));

  if (stats.drives === 0) {
    return (
      <Card className="mt-6 text-center">
        <p className="font-display text-2xl font-extrabold uppercase">No drives yet</p>
        <p className="mt-1 text-muted">Finish today’s game and your numbers start piling up here.</p>
        <ButtonLink href="/" variant="primary" className="mt-5">
          Play today’s game
        </ButtonLink>
      </Card>
    );
  }

  const maxResult = Math.max(...stats.results.map((r) => r.count), 1);
  const maxTier = Math.max(...stats.tiers.map((t) => t.count), 1);

  return (
    <div className="mt-6 space-y-5">
      <dl className="grid grid-cols-3 gap-3">
        <Tile label="Drives" value={stats.drives} />
        <Tile label="Avg yards" value={stats.averageYards.toFixed(1)} />
        <Tile
          label="Best drive"
          value={stats.bestDrive?.totalYards ?? 0}
          sub={stats.bestDrive ? `#${stats.bestDrive.number} · ${shortDate(stats.bestDrive.date)}` : undefined}
        />
        <Tile label="Touchdowns" value={stats.touchdowns} accent />
        <Tile label="Streak" value={stats.currentStreak} sub="days in a row" />
        <Tile label="Best streak" value={stats.bestStreak} sub="days" />
      </dl>

      <Card>
        <h2 className="font-display text-lg font-bold tracking-wide text-muted uppercase">Drive results</h2>
        <ul className="mt-3 space-y-2">
          {[...stats.results].reverse().map((r) => (
            <li key={r.key} className="grid grid-cols-[8.5rem_1fr_2rem] items-center gap-3 text-sm">
              <span className={r.key === "touchdown" ? "font-semibold text-blaze" : ""}>{r.label}</span>
              <span className="h-5 overflow-hidden rounded bg-white/[0.06]" aria-hidden="true">
                <span
                  className="block h-full rounded"
                  style={{
                    width: `${r.count ? Math.max(4, (r.count / maxResult) * 100) : 0}%`,
                    background: r.key === "touchdown" ? "var(--color-blaze)" : "rgb(244 241 232 / 0.5)",
                  }}
                />
              </span>
              <span className="tabular text-right font-semibold">{r.count}</span>
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="font-display text-lg font-bold tracking-wide text-muted uppercase">Plays by tier</h2>
          <p className="text-xs text-dim">{stats.totalPlays} plays</p>
        </div>
        <ul className="mt-3 space-y-2">
          {[...stats.tiers]
            .reverse()
            .filter((t) => t.key !== "hail-mary" || t.count > 0)
            .map((t) => (
            <li key={t.key} className="grid grid-cols-[8.5rem_1fr_2rem] items-center gap-3 text-sm">
              <span className="flex items-center gap-2">
                <span className="h-3 w-3 rounded-[3px]" style={{ background: TIER_COLOR[t.key] }} aria-hidden="true" />
                {t.label}
                <span className="text-xs text-dim">
                  {tierInfo(t.key).minYards === tierInfo(t.key).maxYards
                    ? tierInfo(t.key).minYards
                    : `${tierInfo(t.key).minYards}–${tierInfo(t.key).maxYards}`}
                </span>
              </span>
              <span className="h-5 overflow-hidden rounded bg-white/[0.06]" aria-hidden="true">
                <span
                  className="block h-full rounded"
                  style={{
                    width: `${t.count ? Math.max(4, (t.count / maxTier) * 100) : 0}%`,
                    background: TIER_COLOR[t.key],
                  }}
                />
              </span>
              <span className="tabular text-right font-semibold">{t.count}</span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-dim">
          {stats.totalPlays
            ? `${(stats.tiers.reduce((a, t) => a + t.yards, 0) / stats.totalPlays).toFixed(1)} yards per play on average.`
            : ""}
        </p>
      </Card>
      <p className="text-center text-xs text-dim">Stats live in this browser only.</p>
    </div>
  );
}

function Tile({ label, value, sub, accent }: { label: string; value: number | string; sub?: string; accent?: boolean }) {
  return (
    <div className="rounded-2xl border border-line bg-navy/80 px-3 py-3">
      <dt className="text-[11px] font-semibold tracking-wider text-muted uppercase">{label}</dt>
      <dd className={`font-display tabular mt-0.5 text-4xl leading-none font-black ${accent ? "text-blaze" : ""}`}>{value}</dd>
      {sub ? <dd className="mt-1 truncate text-[11px] text-dim">{sub}</dd> : null}
    </div>
  );
}
