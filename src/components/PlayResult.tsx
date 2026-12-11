"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { tierForYards, tierInfo } from "@/lib/game";
import type { AnswerResult, PlayPrompt } from "@/lib/types";
import { TIER_COLOR } from "./Field";
import { pct, plural } from "./format";
import { Button } from "./ui";

/** Counts up to `to` once; static when the user prefers reduced motion. */
function useCountUp(to: number, ms = 750): number {
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || to === 0) {
      const id = requestAnimationFrame(() => setValue(to));
      return () => cancelAnimationFrame(id);
    }
    let raf = 0;
    const start = performance.now() + 150;
    const step = (t: number) => {
      const k = Math.max(0, Math.min(1, (t - start) / ms));
      setValue(Math.round(to * (1 - Math.pow(1 - k, 3))));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to, ms]);
  return value;
}

export function headline(result: AnswerResult): { label: string; blurb: string } {
  if (result.outcome === "timeout") return { label: "Delay of Game", blurb: "The play clock hit zero. No gain." };
  if (result.outcome === "pass") return { label: "Took a Knee", blurb: "Safe and sound. No gain on the play." };
  if (!result.valid) return { label: "Incomplete", blurb: "Not an accepted answer. No gain on the play." };
  const tier = tierInfo(result.tier);
  return { label: tier.label, blurb: tier.blurb };
}

function rarityLine(r: AnswerResult): string {
  if (r.rarity <= 0) return `${pct(r.share)} of players said this — the most common answer.`;
  const lead = r.share < 0.001 ? "Fewer than 0.1%" : r.share < 0.1 ? `Only ${pct(r.share)}` : pct(r.share);
  const rarer = Math.round(r.rarity * 100);
  const tail = rarer >= 100 ? "rarer than almost every other answer" : `rarer than ${Math.max(1, rarer)}% of answers`;
  return `${lead} of players said this — ${tail}.`;
}

function basisLine(r: AnswerResult): string {
  return r.sampleSize > 0
    ? `Based on ${plural(r.sampleSize, "answer")} so far.`
    : "Nobody has answered this yet, so these figures are estimated from how well known each answer is.";
}

export function PlayResult({
  play,
  result,
  label,
  nextLabel,
  onNext,
  children,
}: {
  play: PlayPrompt;
  result: AnswerResult;
  label: string;
  nextLabel: string;
  onNext: () => void;
  /** Shown under the reveal, before the next button (practice: the full answer list). */
  children?: ReactNode;
}) {
  const yards = useCountUp(result.yards);
  const { label: title, blurb } = headline(result);
  const color = TIER_COLOR[result.tier];
  const big = result.yards >= 16;
  const nextRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const maxShare = Math.max(...result.reveal.top.map((a) => a.share), 0.0001);
  const mineId = result.answer?.id;

  useEffect(() => {
    headingRef.current?.focus({ preventScroll: true });
  }, []);

  return (
    <section aria-labelledby="result-title" className="animate-rise">
      <p className="text-xs font-semibold tracking-wider text-muted uppercase">{label}</p>
      <p className="mt-1 text-sm text-muted">{play.prompt}</p>

      {result.hailMary ? (
        <div
          role="status"
          className="mt-4 rounded-2xl border-2 px-4 py-3 text-center"
          style={{
            borderColor: "var(--color-tier-hail-mary)",
            background: "color-mix(in srgb, var(--color-tier-hail-mary) 14%, transparent)",
          }}
        >
          <p
            className="font-display text-3xl leading-none font-black tracking-wide uppercase"
            style={{ color: "var(--color-tier-hail-mary)" }}
          >
            <span aria-hidden="true">🏈 </span>You hit the Hail Mary!
          </p>
          <p className="mt-1.5 text-sm text-chalk">
            {result.answer?.name ?? "Your answer"} was this question’s one secret answer out of{" "}
            {result.reveal.totalAnswers.toLocaleString("en-US")}. Touchdown: +{result.yards} yards.
          </p>
        </div>
      ) : null}

      <div className="mt-4 flex items-end gap-4">
        <p
          className={`font-display tabular text-[5.5rem] leading-[0.8] font-black ${big ? "[text-shadow:0_0_32px_rgba(255,91,20,0.55)]" : ""}`}
          style={{ color: result.yards > 0 ? (big ? "var(--color-blaze)" : "var(--color-chalk)") : "var(--color-dim)" }}
          aria-hidden="true"
        >
          {result.yards > 0 ? `+${yards}` : "0"}
        </p>
        <div className="pb-1">
          <h2
            id="result-title"
            ref={headingRef}
            tabIndex={-1}
            className="font-display text-3xl leading-none font-extrabold tracking-wide uppercase focus:outline-none focus-visible:outline-none"
            style={{ color }}
          >
            <span className="sr-only">{result.yards} yards. </span>
            {title}
          </h2>
          <p className="mt-1.5 text-sm text-muted">{blurb}</p>
        </div>
      </div>

      {result.answer ? (
        <div className="mt-5 rounded-2xl border border-line bg-navy/80 p-4">
          <div className="flex items-start gap-3">
            <span
              className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-sm font-black ${
                result.valid ? "bg-turf-bright text-night" : "bg-danger/90 text-night"
              }`}
              aria-hidden="true"
            >
              {result.valid ? "✓" : "✕"}
            </span>
            <div className="min-w-0">
              <p className="text-lg font-bold">
                {result.answer.name}
                <span className="sr-only">{result.valid ? " — correct" : " — not accepted"}</span>
              </p>
              {result.valid && result.answer.detail ? (
                <p className="text-sm text-muted">{result.answer.detail}</p>
              ) : null}
              {result.valid ? (
                <p className="mt-2 text-sm text-chalk">{rarityLine(result)}</p>
              ) : (
                <p className="mt-1 text-sm text-muted">Wasn’t one of the accepted answers.</p>
              )}
            </div>
          </div>
        </div>
      ) : null}

      <div className="mt-6">
        <div className="flex items-baseline justify-between gap-3">
          <h3 className="font-display text-lg font-bold tracking-wide text-muted uppercase">Most common answers</h3>
          <p className="text-xs text-dim">{plural(result.reveal.totalAnswers, "accepted answer")}</p>
        </div>
        <ol className="mt-3 space-y-2.5">
          {result.reveal.top.map((a) => (
            <li key={a.id} className="grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1">
              <span className={`truncate text-sm ${a.id === mineId ? "font-bold text-chalk" : "text-chalk/90"}`}>
                {a.name}
                {a.id === mineId ? <span className="ml-1.5 text-xs font-semibold text-amber">You</span> : null}
              </span>
              <span className="tabular text-right text-xs text-muted">
                {pct(a.share)} · <span className="font-semibold text-chalk">+{a.yards}</span>
              </span>
              <span className="col-span-2 h-1.5 overflow-hidden rounded-full bg-white/[0.07]" aria-hidden="true">
                <span
                  className="block h-full rounded-full"
                  style={{
                    width: `${Math.max(2, (a.share / maxShare) * 100)}%`,
                    background: a.id === mineId ? "var(--color-amber)" : "rgb(244 241 232 / 0.45)",
                  }}
                />
              </span>
            </li>
          ))}
        </ol>
      </div>

      {result.reveal.deepCuts.length ? (
        <div className="mt-6">
          <h3 className="font-display text-lg font-bold tracking-wide text-muted uppercase">Deep cuts you could have said</h3>
          <ul className="mt-2 divide-y divide-line">
            {result.reveal.deepCuts.map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3 py-2.5">
                <span className="min-w-0">
                  <span className="block truncate text-sm font-semibold">{a.name}</span>
                  {a.detail ? <span className="block truncate text-xs text-muted">{a.detail}</span> : null}
                </span>
                <span
                  className="font-display tabular shrink-0 text-xl font-extrabold"
                  style={{ color: TIER_COLOR[tierForYards(a.yards).key] }}
                >
                  +{a.yards}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <p className="mt-5 text-xs leading-relaxed text-dim">{basisLine(result)}</p>

      {children}

      <div className="sticky bottom-0 z-10 -mx-4 mt-6 bg-gradient-to-t from-night via-night/95 to-transparent px-4 pt-6 pb-[max(1rem,env(safe-area-inset-bottom))]">
        <Button ref={nextRef} variant="primary" className="w-full" onClick={onNext}>
          {nextLabel}
        </Button>
      </div>
    </section>
  );
}
