"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/client/api";
import { getPlayerId } from "@/lib/client/storage";
import { msUntilNextGame, shareOrCopy, shareText, type ShareOutcome } from "@/lib/client/share";
import { driveResultForYards, gameDateFor, tierInfo } from "@/lib/game";
import type { AnswerResult, DayStatsResponse, DriveSummary, PlayPrompt } from "@/lib/types";
import { AnswerList } from "./AnswerList";
import { Field, FieldCaption, TIER_COLOR } from "./Field";
import { headline } from "./PlayResult";
import { longDate, pct, plural } from "./format";
import { Button, ButtonLink, Card } from "./ui";

export function DriveSummaryView({
  summary,
  plays,
  progress,
  animate,
}: {
  summary: DriveSummary;
  plays: PlayPrompt[];
  progress: (AnswerResult | null)[];
  /** True right after the final play (vs. returning later in the day). */
  animate: boolean;
}) {
  const result = driveResultForYards(summary.totalYards);
  const td = result.key === "touchdown";
  const results = progress.filter((r): r is AnswerResult => r !== null);

  return (
    <section aria-labelledby="summary-title" className="animate-rise">
      <p className="text-xs font-semibold tracking-wider text-muted uppercase">
        Game #{summary.number} · {longDate(summary.date)} · Final
      </p>
      <div className="mt-3 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <h1
          id="summary-title"
          className={`font-display leading-[0.85] font-black uppercase ${
            td
              ? "td-flash text-6xl text-blaze [text-shadow:0_0_40px_rgba(255,91,20,0.6)] sm:text-7xl"
              : "text-5xl sm:text-6xl"
          }`}
        >
          {result.label}
        </h1>
        <p className="font-display tabular text-5xl leading-none font-black sm:text-6xl">
          {summary.totalYards}
          <span className="ml-1.5 text-2xl font-bold text-muted">yds</span>
        </p>
      </div>
      <p className="mt-2 text-muted">{result.blurb}</p>

      <div className="mt-5 overflow-hidden rounded-xl shadow-[0_20px_50px_-20px_rgba(0,0,0,0.9)] ring-1 ring-white/10">
        <Field plays={results} animateLast={animate} />
      </div>
      <div className="mt-2">
        <FieldCaption yards={summary.totalYards} plays={results.length} />
      </div>

      <Comparison summary={summary} />

      <div className="mt-6 grid gap-3 sm:grid-cols-[1fr_1fr]">
        <ShareButton summary={summary} results={results} />
        <ButtonLink href="/practice" variant="secondary">
          Keep playing in Practice
        </ButtonLink>
      </div>

      <NextGameCountdown />

      <Card className="mt-6">
        <h2 className="font-display text-lg font-bold tracking-wide text-muted uppercase">Play by play</h2>
        <p className="mt-1 text-sm text-dim">
          Open any play to see every accepted answer, the Hail Mary, and what each one was worth.
        </p>
        <ol className="mt-2 divide-y divide-line">
          {plays.map((p, i) => {
            const r = progress[i];
            if (!r) return null;
            const h = headline(r);
            return (
              <li key={p.id} className="grid grid-cols-[auto_1fr_auto] items-start gap-3 py-3">
                <span
                  className="mt-1 h-3.5 w-3.5 rounded-[4px]"
                  style={{ background: TIER_COLOR[r.tier] }}
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <p className="text-sm text-muted">
                    {r.questionId === p.id ? p.prompt : "This question has since been replaced."}
                  </p>
                  <p className="mt-0.5 font-semibold">
                    {r.answer ? r.answer.name : <span className="text-muted">No answer</span>}
                    {r.answer && r.valid && r.answer.detail ? (
                      <span className="font-normal text-muted"> · {r.answer.detail}</span>
                    ) : null}
                  </p>
                  <p className="text-xs font-semibold tracking-wide uppercase" style={{ color: TIER_COLOR[r.tier] }}>
                    {h.label}
                  </p>
                </div>
                <span className="font-display tabular text-2xl font-extrabold">
                  {r.yards > 0 ? `+${r.yards}` : "0"}
                </span>
                {r.questionId === p.id ? (
                  <div className="col-span-3 -mt-2 sm:pl-[26px]">
                    <AnswerList
                      query={{ questionId: p.id, mode: "daily", date: summary.date, playerId: getPlayerId() }}
                      result={r}
                      hailMary={p.hailMary}
                    />
                  </div>
                ) : null}
              </li>
            );
          })}
        </ol>
      </Card>
    </section>
  );
}

function Comparison({ summary }: { summary: DriveSummary }) {
  const [stats, setStats] = useState<DayStatsResponse | null>(null);
  useEffect(() => {
    let live = true;
    api.dayStats({ date: summary.date }).then(
      (s) => live && setStats(s),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [summary.date]);

  const hasCompare = summary.beatPct !== null || summary.averageYards !== null;
  const hist = stats && stats.players > 0 ? stats.histogram : null;
  const maxBucket = hist ? Math.max(...hist, 1) : 1;
  const mine = Math.min(20, Math.floor(summary.totalYards / 5));

  return (
    <Card className="mt-5">
      {hasCompare ? (
        <div className="grid grid-cols-2 gap-4">
          {summary.beatPct !== null ? (
            <div>
              <p className="font-display tabular text-4xl font-black text-turf-bright">{pct(summary.beatPct)}</p>
              <p className="text-sm text-muted">of players out-gained</p>
            </div>
          ) : null}
          {summary.averageYards !== null ? (
            <div>
              <p className="font-display tabular text-4xl font-black">{Math.round(summary.averageYards)}</p>
              <p className="text-sm text-muted">average yards today</p>
            </div>
          ) : null}
        </div>
      ) : (
        <p className="text-sm text-muted">
          {summary.players > 1
            ? `${plural(summary.players, "player")} have finished today. Comparisons unlock once a few more drives are in.`
            : "You’re one of the first to finish today. Check back later to see how your drive stacks up."}
        </p>
      )}
      {hist ? (
        <figure className="mt-4">
          <div className="flex h-16 items-end gap-[3px]" aria-hidden="true">
            {hist.map((n, i) => (
              <span
                key={i}
                className="flex-1 rounded-t-[3px]"
                style={{
                  height: `${Math.max(4, (n / maxBucket) * 100)}%`,
                  background: i === mine ? "var(--color-blaze)" : "rgb(244 241 232 / 0.22)",
                }}
              />
            ))}
          </div>
          <div className="mt-1 flex justify-between text-[11px] text-dim" aria-hidden="true">
            <span>0</span>
            <span>50</span>
            <span>100+ yds</span>
          </div>
          <figcaption className="mt-1 text-xs text-dim">
            Today’s drives{stats ? ` (${plural(stats.players, "player")})` : ""}. Yours is highlighted.
          </figcaption>
        </figure>
      ) : null}
    </Card>
  );
}

function ShareButton({ summary, results }: { summary: DriveSummary; results: AnswerResult[] }) {
  const [outcome, setOutcome] = useState<ShareOutcome | null>(null);
  useEffect(() => {
    if (!outcome) return;
    const t = window.setTimeout(() => setOutcome(null), 2600);
    return () => window.clearTimeout(t);
  }, [outcome]);
  return (
    <>
      <Button
        variant="primary"
        className="w-full"
        onClick={async () => {
          const text = shareText({
            number: summary.number,
            totalYards: summary.totalYards,
            tiers: results.map((r) => r.tier),
            url: window.location.origin,
          });
          setOutcome(await shareOrCopy(text));
        }}
      >
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 15 V3 M7.5 7.5 L12 3 L16.5 7.5" />
          <path d="M5 12 V20 H19 V12" />
        </svg>
        Share result
        <span className="ml-1 tracking-tighter" aria-hidden="true">
          {results.map((r) => tierInfo(r.tier).emoji).join("")}
        </span>
      </Button>
      <p className="order-last -mt-1.5 min-h-5 text-center text-sm text-turf-bright sm:col-span-2" role="status" aria-live="polite">
        {outcome === "copied"
          ? "Copied to clipboard. No spoilers inside."
          : outcome === "shared"
            ? "Shared."
            : outcome === "failed"
              ? "Couldn’t copy. Try again."
              : ""}
      </p>
    </>
  );
}

function formatCountdown(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

export function NextGameCountdown() {
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    const target = Date.now() + msUntilNextGame(new Date(), gameDateFor);
    const tick = () => setLeft(Math.max(0, target - Date.now()));
    const raf = requestAnimationFrame(tick);
    const id = window.setInterval(tick, 1000);
    return () => {
      cancelAnimationFrame(raf);
      window.clearInterval(id);
    };
  }, []);
  return (
    <div className="mt-4 flex items-center justify-center gap-3 rounded-xl border border-line bg-black/30 px-4 py-3">
      <span className="text-sm text-muted">Next game kicks off in</span>
      <span className="font-display tabular min-w-[5.5ch] text-2xl font-extrabold text-amber" role="timer">
        {left === null ? "–:––:––" : formatCountdown(left)}
      </span>
    </div>
  );
}
