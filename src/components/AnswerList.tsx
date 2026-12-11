"use client";

import { useEffect, useMemo, useState } from "react";
import { api, describeError, type AnswerListParams } from "@/lib/client/api";
import { HAIL_MARY_YARDS, tierInfo } from "@/lib/game";
import type { AnswerListEntry, AnswerListResponse, AnswerResult, TierKey } from "@/lib/types";
import { TIER_COLOR } from "./Field";
import { pct, plural } from "./format";

/** Tiers in the order the list shows them: rarest first, the way the answers were worth most. */
const ORDER: TierKey[] = ["bomb", "deep-shot", "chunk", "first-down", "checkdown", "sneak"];
/** Rows shown per tier before "Show all". */
const PAGE = 20;

function shareText(share: number): string {
  return share < 0.001 ? "<0.1%" : pct(share);
}

/**
 * Every accepted answer of one finished play, grouped by the tier it is worth right now, with the
 * Hail Mary revealed on top. Loaded on first open: a daily play's list is only served once the
 * drive is over. `startOpen` opens (and loads) it straight away.
 */
export function AnswerList({
  query: params,
  result,
  hailMary = false,
  startOpen = false,
}: {
  query: AnswerListParams;
  result: AnswerResult;
  /** The question has a Hail Mary: the button says the list reveals it. */
  hailMary?: boolean;
  startOpen?: boolean;
}) {
  const { questionId } = params;
  const key = JSON.stringify(params);
  const [open, setOpen] = useState(startOpen);
  const [data, setData] = useState<AnswerListResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const total = result.reveal.totalAnswers;
  const panelId = `answers-${questionId.replace(/[^a-z0-9-]/gi, "-")}`;

  useEffect(() => {
    if (!open || data) return;
    let live = true;
    api.answerList(JSON.parse(key) as AnswerListParams).then(
      (d) => live && (setData(d), setError(null)),
      (e) => live && setError(describeError(e)),
    );
    return () => {
      live = false;
    };
  }, [open, data, key, attempt]);

  return (
    <div className="mt-2">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-white/15 bg-white/[0.06] px-3 text-sm font-semibold text-chalk hover:bg-white/10"
      >
        {open
          ? "Hide answers"
          : `See all ${total.toLocaleString("en-US")} answers${hailMary && !result.hailMary ? " and the Hail Mary" : ""}`}
        <svg viewBox="0 0 12 12" className={`h-3 w-3 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true">
          <path d="M2 4 L6 8 L10 4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      </button>
      {open ? (
        <div id={panelId} className="mt-3">
          {data ? (
            <Breakdown data={data} mine={result.valid ? (result.answer?.id ?? null) : null} />
          ) : error ? (
            <p role="alert" className="text-sm text-danger">
              {error}{" "}
              <button type="button" className="underline" onClick={() => setAttempt((a) => a + 1)}>
                Try again
              </button>
            </p>
          ) : (
            <p className="text-sm text-muted" role="status">
              Loading every answer…
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}

function Breakdown({ data, mine }: { data: AnswerListResponse; mine: string | null }) {
  const [query, setQuery] = useState("");
  const hm = data.hailMary ? data.answers.find((a) => a[0] === data.hailMary) : undefined;
  const groups = useMemo(() => {
    const by = new Map<TierKey, AnswerListEntry[]>();
    for (const a of data.answers) {
      if (a[0] === data.hailMary) continue;
      const list = by.get(a[5]) ?? [];
      list.push(a);
      by.set(a[5], list);
    }
    // Rarest first inside a tier too.
    return ORDER.map((key) => ({ key, rows: (by.get(key) ?? []).reverse() })).filter((g) => g.rows.length);
  }, [data]);
  const q = query.trim().toLowerCase();
  const match = (a: AnswerListEntry) => !q || a[1].toLowerCase().includes(q);
  const mineTier = mine ? data.answers.find((a) => a[0] === mine && a[0] !== data.hailMary)?.[5] : undefined;

  return (
    <div>
      <ul className="flex flex-wrap gap-1.5" aria-label="Answers by tier">
        {hm ? <TierChip tier="hail-mary" count={1} /> : null}
        {groups.map((g) => (
          <TierChip key={g.key} tier={g.key} count={g.rows.length} />
        ))}
      </ul>
      <p className="mt-2 text-xs text-dim">
        {data.sampleSize > 0
          ? `Yards each answer is worth now, from ${plural(data.sampleSize, "answer")} so far.`
          : "Nobody has answered yet, so yards are estimated from how well known each answer is."}
      </p>

      {hm ? (
        <div
          className="mt-3 rounded-xl border px-3 py-2.5"
          style={{ borderColor: TIER_COLOR["hail-mary"], background: "rgb(255 209 102 / 0.1)" }}
        >
          <p className="text-xs font-bold tracking-wider uppercase" style={{ color: TIER_COLOR["hail-mary"] }}>
            🏈 The Hail Mary
          </p>
          <div className="mt-1 flex items-baseline justify-between gap-3">
            <p className="min-w-0 font-semibold">
              {hm[1]}
              {hm[2] ? <span className="font-normal text-muted"> · {hm[2]}</span> : null}
              {hm[0] === mine ? <YouTag /> : null}
            </p>
            <span className="font-display tabular text-xl font-extrabold" style={{ color: TIER_COLOR["hail-mary"] }}>
              +{HAIL_MARY_YARDS}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-muted">The one secret answer. Naming it was a touchdown.</p>
        </div>
      ) : null}

      {data.answers.length > PAGE ? (
        <label className="mt-3 block">
          <span className="sr-only">Find an answer</span>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={`Search ${data.answers.length.toLocaleString("en-US")} answers`}
            className="min-h-10 w-full rounded-lg border border-line bg-black/30 px-3 text-sm text-chalk placeholder:text-dim focus:border-white/30 focus:outline-none"
          />
        </label>
      ) : null}

      <div className="mt-3 space-y-3">
        {groups.map((g) => (
          <TierGroup
            key={`${g.key}:${q}`}
            tier={g.key}
            rows={g.rows.filter(match)}
            mine={mine}
            startOpen={Boolean(q) || g.key === mineTier}
          />
        ))}
        {q && !groups.some((g) => g.rows.some(match)) && !(hm && match(hm)) ? (
          <p className="text-sm text-muted">No accepted answer matches “{query.trim()}”.</p>
        ) : null}
      </div>
    </div>
  );
}

function TierChip({ tier, count }: { tier: TierKey; count: number }) {
  return (
    <li
      className="inline-flex items-center gap-1.5 rounded-full border border-line bg-black/30 px-2.5 py-1 text-xs font-semibold"
      title={tierInfo(tier).label}
    >
      <span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: TIER_COLOR[tier] }} aria-hidden="true" />
      {tierInfo(tier).label}
      <span className="tabular text-muted">{count.toLocaleString("en-US")}</span>
    </li>
  );
}

function YouTag() {
  return (
    <span className="ml-2 rounded bg-blaze px-1.5 py-0.5 align-middle text-[10px] font-bold tracking-wider text-white uppercase">
      You
    </span>
  );
}

function TierGroup({
  tier,
  rows,
  mine,
  startOpen,
}: {
  tier: TierKey;
  rows: AnswerListEntry[];
  mine: string | null;
  startOpen: boolean;
}) {
  const info = tierInfo(tier);
  const [all, setAll] = useState(startOpen && rows.length <= 200);
  if (!rows.length) return null;
  const mineIndex = mine ? rows.findIndex((r) => r[0] === mine) : -1;
  const shown = all ? rows : rows.slice(0, PAGE);
  // Keep the player's own answer in view even when the group is collapsed.
  const extra = !all && mineIndex >= PAGE ? [rows[mineIndex]] : [];
  const range = info.minYards === info.maxYards ? `${info.minYards} yds` : `${info.minYards}–${info.maxYards} yds`;
  return (
    <section className="rounded-xl border border-line bg-black/20">
      <header
        className="flex items-baseline justify-between gap-3 border-b border-line px-3 py-2"
        style={{ boxShadow: `inset 3px 0 0 ${TIER_COLOR[tier]}` }}
      >
        <h4 className="font-display text-base font-bold tracking-wide uppercase" style={{ color: TIER_COLOR[tier] }}>
          {info.label}
        </h4>
        <span className="text-xs text-muted">
          {range} · {plural(rows.length, "answer")}
        </span>
      </header>
      <ol className="divide-y divide-line/60">
        {[...shown, ...extra].map((r) => (
          <li
            key={r[0]}
            className={`grid grid-cols-[1fr_auto_auto] items-baseline gap-3 px-3 py-1.5 text-sm ${
              r[0] === mine ? "bg-blaze/15" : ""
            }`}
          >
            <span className="min-w-0 truncate">
              <span className="font-semibold">{r[1]}</span>
              {r[2] ? <span className="text-muted"> · {r[2]}</span> : null}
              {r[0] === mine ? <YouTag /> : null}
            </span>
            <span className="tabular text-xs text-muted">{shareText(r[3])}</span>
            <span className="font-display tabular w-9 text-right font-extrabold">+{r[4]}</span>
          </li>
        ))}
      </ol>
      {rows.length > PAGE ? (
        <button
          type="button"
          onClick={() => setAll((a) => !a)}
          className="min-h-10 w-full border-t border-line text-sm font-semibold text-muted hover:bg-white/5 hover:text-chalk"
        >
          {all ? "Show fewer" : `Show all ${rows.length.toLocaleString("en-US")}`}
        </button>
      ) : null}
    </section>
  );
}
