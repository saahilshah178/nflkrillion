"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, describeError, notApplicable } from "@/lib/client/api";
import {
  clearClock,
  clockKey,
  getPlayerId,
  loadDrive,
  peekClock,
  pruneOtherDays,
  recordHistory,
  saveDrive,
  startClock,
  type LocalDrive,
} from "@/lib/client/storage";
import { clockOverride } from "@/lib/client/test-hooks";
import { preloadUniverse } from "@/lib/client/universe";
import {
  driveResultForYards,
  gameDateFor,
  gameNumberFor,
  PLAY_CLOCK_SECONDS,
  PLAYS_PER_DRIVE,
} from "@/lib/game";
import type { AnswerRequest, AnswerResult, DailyResponse, DriveSummary } from "@/lib/types";
import { Wordmark } from "./Brand";
import { DriveSummaryView } from "./DriveSummaryView";
import { Field, FieldCaption } from "./Field";
import { HowItWorks } from "./HowItWorks";
import { longDate } from "./format";
import { PlayCard, type PlayChoice, type PlayRejection } from "./PlayCard";
import { PlayResult } from "./PlayResult";
import { Button, ErrorNote } from "./ui";

type View =
  | { kind: "presnap" }
  | { kind: "play"; index: number }
  | { kind: "result"; index: number }
  | { kind: "summary"; fresh: boolean };

interface Submit {
  index: number;
  choice: PlayChoice;
  pending: boolean;
  error: string | null;
}

/** Owns the game day: detects midnight rollover and remounts the drive for a new date. */
export function DailyGame() {
  const [date, setDate] = useState(() => gameDateFor());
  const [nextDate, setNextDate] = useState<string | null>(null);

  useEffect(() => {
    const check = () => {
      const now = gameDateFor();
      setNextDate(now !== date ? now : null);
    };
    const id = window.setInterval(check, 30_000);
    const onVisible = () => document.visibilityState === "visible" && check();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [date]);

  return (
    <>
      {nextDate ? (
        <div
          role="status"
          className="mb-4 flex animate-rise flex-wrap items-center justify-between gap-3 rounded-xl border border-amber/40 bg-amber/10 px-4 py-3"
        >
          <span className="text-sm">
            <strong className="font-semibold">Game #{gameNumberFor(nextDate)} is live.</strong> A new drive starts now.
          </span>
          <Button
            variant="secondary"
            className="min-h-11 py-0 text-sm"
            onClick={() => {
              setDate(nextDate);
              setNextDate(null);
            }}
          >
            Play today’s game
          </Button>
        </div>
      ) : null}
      <DailyDrive key={date} date={date} />
    </>
  );
}

function localSummary(date: string, progress: (AnswerResult | null)[]): DriveSummary {
  const total = progress.reduce((a, r) => a + (r?.yards ?? 0), 0);
  return {
    date,
    number: gameNumberFor(date),
    totalYards: total,
    result: driveResultForYards(total).key,
    players: 0,
    beatPct: null,
    averageYards: null,
  };
}

function reconcile(daily: DailyResponse, local: LocalDrive | null) {
  const ids = daily.plays.map((p) => p.id);
  const sameGame = local !== null && local.questionIds.join("|") === ids.join("|");
  // The server is the source of truth whenever it reports progress for this player.
  const progress =
    daily.progress.length > 0
      ? ids.map((_, i) => daily.progress[i] ?? null)
      : ids.map((_, i) => (sameGame ? (local.progress[i] ?? null) : null));
  const done = progress.length > 0 && progress.every(Boolean);
  const summary = daily.summary ?? (done ? (sameGame && local.summary ? local.summary : localSummary(daily.date, progress)) : null);
  return { progress, summary, done };
}

function DailyDrive({ date }: { date: string }) {
  const [local] = useState(() => {
    pruneOtherDays(date);
    return loadDrive(date);
  });
  const [daily, setDaily] = useState<DailyResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [progress, setProgress] = useState<(AnswerResult | null)[]>(() => local?.progress ?? []);
  const [summary, setSummary] = useState<DriveSummary | null>(() => local?.summary ?? null);
  const [view, setView] = useState<View>(() => (local?.summary ? { kind: "summary", fresh: false } : { kind: "presnap" }));
  const [clock, setClock] = useState<{ deadline: number; seconds: number } | null>(null);
  const [submit, setSubmit] = useState<Submit | null>(null);
  const [rejection, setRejection] = useState<(PlayRejection & { index: number }) | null>(null);
  const rejections = useRef(0);
  const busy = useRef(false);
  const topRef = useRef<HTMLDivElement>(null);

  const seconds = daily ? (clockOverride() ?? daily.clockSeconds ?? PLAY_CLOCK_SECONDS) : PLAY_CLOCK_SECONDS;

  const persist = useCallback(
    (d: DailyResponse, prog: (AnswerResult | null)[], sum: DriveSummary | null) => {
      saveDrive({ date, number: d.number, questionIds: d.plays.map((p) => p.id), progress: prog, summary: sum });
      if (sum && prog.every(Boolean)) {
        recordHistory({
          date,
          number: d.number,
          totalYards: sum.totalYards,
          plays: prog.map((r) => ({ yards: r?.yards ?? 0, tier: r?.tier ?? "incomplete" })),
        });
      }
    },
    [date],
  );

  const beginPlay = useCallback(
    (d: DailyResponse, index: number, secs: number) => {
      const start = startClock(clockKey(date, d.plays[index].id), Date.now());
      setClock({ deadline: start + secs * 1000, seconds: secs });
      setSubmit(null);
      setRejection(null);
      setView({ kind: "play", index });
      preloadUniverse(d.plays[index].entityType).catch(() => {});
      topRef.current?.scrollIntoView({ block: "start" });
    },
    [date],
  );

  // Load (and reload on retry) today's game from the server.
  useEffect(() => {
    let live = true;
    api.daily({ date, playerId: getPlayerId() }).then(
      (d) => {
        if (!live) return;
        const r = reconcile(d, local);
        setDaily(d);
        setLoadError(null);
        setProgress(r.progress);
        setSummary(r.summary);
        persist(d, r.progress, r.summary);
        if (r.done) {
          setView({ kind: "summary", fresh: false });
          return;
        }
        const next = r.progress.findIndex((x) => x === null);
        // A play whose clock already started resumes (or times out) immediately.
        if (next >= 0 && peekClock(clockKey(date, d.plays[next].id)) !== null) {
          beginPlay(d, next, clockOverride() ?? d.clockSeconds ?? PLAY_CLOCK_SECONDS);
        } else {
          setView((v) => (v.kind === "summary" ? { kind: "presnap" } : v));
        }
      },
      (err) => {
        if (live) setLoadError(describeError(err));
      },
    );
    return () => {
      live = false;
    };
  }, [date, attempt, local, persist, beginPlay]);

  const send = useCallback(
    async (index: number, choice: PlayChoice) => {
      if (!daily || busy.current) return;
      busy.current = true;
      setSubmit({ index, choice, pending: true, error: null });
      const play = daily.plays[index];
      const body: AnswerRequest = {
        questionId: play.id,
        entityId: choice.kind === "answer" ? choice.entityId : null,
        ...(choice.kind === "answer" ? {} : { outcome: choice.kind }),
        mode: "daily",
        date,
        playerId: getPlayerId(),
      };
      try {
        const res = await api.answer(body);
        const prog = daily.plays.map((_, i) => (i === index ? res.result : (progress[i] ?? null)));
        const done = res.daily?.done ?? prog.every(Boolean);
        const sum = res.daily?.summary ?? (done ? localSummary(date, prog) : null);
        setProgress(prog);
        setSummary(sum);
        persist(daily, prog, sum);
        clearClock(clockKey(date, play.id));
        setSubmit(null);
        setView({ kind: "result", index });
        const upcoming = daily.plays[index + 1];
        if (upcoming) preloadUniverse(upcoming.entityType).catch(() => {});
      } catch (err) {
        const refused = notApplicable(err);
        if (refused) {
          // The answer does not fit the question. Nothing was recorded: the play is
          // still open and its clock is still running, so hand the card back.
          rejections.current += 1;
          const name = refused.name ?? (choice.kind === "answer" ? choice.name : null);
          setRejection({ index, seq: rejections.current, name });
          setSubmit(null);
          return;
        }
        const message = describeError(err);
        setSubmit({ index, choice, pending: false, error: message });
        // A client error may mean the play was already recorded elsewhere: resync.
        if (err instanceof ApiError && err.status >= 400 && err.status < 500) setAttempt((a) => a + 1);
      } finally {
        busy.current = false;
      }
    },
    [daily, date, progress, persist],
  );

  const answered = progress.filter((r): r is AnswerResult => r !== null);
  const totalYards = answered.reduce((a, r) => a + r.yards, 0);
  const nextIndex = daily ? progress.findIndex((x) => x === null) : -1;

  if (view.kind === "summary" && summary) {
    return (
      <DriveSummaryView
        summary={summary}
        plays={daily?.plays ?? []}
        progress={progress}
        animate={view.fresh}
      />
    );
  }

  if ((view.kind === "play" || view.kind === "result") && daily) {
    const index = view.index;
    const play = daily.plays[index];
    const label = `Play ${index + 1} of ${daily.plays.length}`;
    const fieldPlays = view.kind === "play" ? answered.slice(0, index) : answered.slice(0, index + 1);
    const yardsShown = fieldPlays.reduce((a, r) => a + r.yards, 0);
    return (
      <div ref={topRef} className="scroll-mt-20">
        <h1 className="sr-only">
          Game #{daily.number}, {label}
        </h1>
        <DriveStrip plays={daily.plays.length} progress={progress} current={index} />
        <div className="mx-auto mt-3 max-w-xl">
          <div className="overflow-hidden rounded-xl shadow-[0_20px_50px_-20px_rgba(0,0,0,0.9)] ring-1 ring-white/10">
            <Field plays={fieldPlays} animateLast={view.kind === "result"} />
          </div>
          <div className="mt-2">
            <FieldCaption yards={yardsShown} plays={fieldPlays.length} />
          </div>
        </div>
        <div className="mt-6">
          {view.kind === "play" ? (
            <PlayCard
              key={play.id}
              play={play}
              label={label}
              clock={clock}
              pending={submit?.index === index && submit.pending}
              submitted={submit?.index === index ? submit.choice : null}
              error={submit?.index === index ? submit.error : null}
              rejected={rejection?.index === index ? rejection : null}
              onSubmit={(choice) => send(index, choice)}
              onRetry={() => submit && send(index, submit.choice)}
            />
          ) : progress[index] ? (
            <PlayResult
              key={play.id}
              play={play}
              result={progress[index]}
              label={label}
              nextLabel={index + 1 < daily.plays.length ? `Next play · ${index + 2} of ${daily.plays.length}` : "See the final drive"}
              onNext={() => {
                if (index + 1 < daily.plays.length) beginPlay(daily, index + 1, seconds);
                else {
                  setView({ kind: "summary", fresh: true });
                  topRef.current?.scrollIntoView({ block: "start" });
                  window.scrollTo({ top: 0 });
                }
              }}
            />
          ) : null}
        </div>
      </div>
    );
  }

  // Pre-snap
  const number = daily?.number ?? gameNumberFor(date);
  const midDrive = answered.length > 0;
  return (
    <div className="animate-fade">
      <div className="pt-2 text-center sm:pt-6">
        <h1>
          <Wordmark size="lg" />
        </h1>
        <p className="mt-3 text-sm font-semibold tracking-[0.18em] text-muted uppercase">
          Game #{number} · {longDate(date)}
        </p>
      </div>

      <div className="mt-6 overflow-hidden rounded-xl shadow-[0_24px_60px_-24px_rgba(0,0,0,0.95)] ring-1 ring-white/10">
        <Field plays={answered} />
      </div>
      {midDrive ? (
        <div className="mt-2">
          <FieldCaption yards={totalYards} plays={answered.length} />
        </div>
      ) : null}

      <div className="mx-auto mt-6 max-w-xl">
        {midDrive ? (
          <p className="text-center text-muted">
            Your drive is in progress. The clock starts as soon as you line up for the next play.
          </p>
        ) : (
          <HowItWorks />
        )}

        <div className="mt-6">
          {loadError ? (
            <ErrorNote message={loadError} onRetry={() => setAttempt((a) => a + 1)} />
          ) : (
            <Button
              variant="primary"
              className="h-14 w-full text-lg"
              disabled={!daily || nextIndex < 0}
              onPointerDown={() => daily && nextIndex >= 0 && preloadUniverse(daily.plays[nextIndex].entityType).catch(() => {})}
              onClick={() => daily && nextIndex >= 0 && beginPlay(daily, nextIndex, seconds)}
            >
              {!daily ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" aria-hidden="true" />
                  Taking the field…
                </>
              ) : midDrive ? (
                `Resume drive · Play ${nextIndex + 1} of ${PLAYS_PER_DRIVE}`
              ) : (
                "Start drive"
              )}
            </Button>
          )}
          <p className="mt-2 text-center text-xs text-dim">
            {daily ? `${daily.clockSeconds}-second play clock per play. It starts when you snap the ball.` : " "}
          </p>
        </div>

        <nav aria-label="More" className="mt-6 flex justify-center gap-2 text-sm">
          <Link href="/how-to-play" className="flex min-h-11 items-center rounded-lg px-3 font-semibold text-muted hover:text-chalk">
            How to play
          </Link>
          <Link href="/stats" className="flex min-h-11 items-center rounded-lg px-3 font-semibold text-muted hover:text-chalk">
            Stats
          </Link>
          <Link href="/practice" className="flex min-h-11 items-center rounded-lg px-3 font-semibold text-muted hover:text-chalk">
            Practice
          </Link>
        </nav>
      </div>
    </div>
  );
}

/** Five pips: one per play, colored once played, ringed for the current one. */
function DriveStrip({
  plays,
  progress,
  current,
}: {
  plays: number;
  progress: (AnswerResult | null)[];
  current: number;
}) {
  return (
    <ol className="flex items-center gap-1.5" aria-label="Plays">
      {Array.from({ length: plays }, (_, i) => {
        const r = progress[i];
        const isCurrent = i === current;
        return (
          <li
            key={i}
            className={`h-2 flex-1 rounded-full ${isCurrent && !r ? "bg-amber" : r ? "" : "bg-white/10"}`}
            style={r ? { background: `var(--color-tier-${r.tier})` } : undefined}
            aria-label={`Play ${i + 1}: ${r ? `${r.yards} yards` : isCurrent ? "current" : "not played"}`}
          />
        );
      })}
    </ol>
  );
}
