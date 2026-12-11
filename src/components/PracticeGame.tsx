"use client";

import { useCallback, useRef, useState } from "react";
import { api, describeError, notApplicable } from "@/lib/client/api";
import { getPlayerId, loadPractice, savePractice, type PracticeState } from "@/lib/client/storage";
import { clockOverride } from "@/lib/client/test-hooks";
import { preloadUniverse } from "@/lib/client/universe";
import type { AnswerResult, PracticeResponse } from "@/lib/types";
import { PlayCard, type PlayChoice, type PlayRejection } from "./PlayCard";
import { AnswerList } from "./AnswerList";
import { PlayResult } from "./PlayResult";
import { Button, ErrorNote } from "./ui";

type View = "ready" | "loading" | "play" | "result";

export function PracticeGame() {
  const [tally, setTally] = useState<PracticeState>(() => loadPractice());
  const [view, setView] = useState<View>("ready");
  const [current, setCurrent] = useState<PracticeResponse | null>(null);
  const [result, setResult] = useState<AnswerResult | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submit, setSubmit] = useState<{ choice: PlayChoice; pending: boolean; error: string | null } | null>(null);
  const [deadline, setDeadline] = useState<number | null>(null);
  const [rejection, setRejection] = useState<PlayRejection | null>(null);
  const rejections = useRef(0);
  const busy = useRef(false);
  const topRef = useRef<HTMLDivElement>(null);

  const update = (next: PracticeState) => {
    setTally(next);
    savePractice(next);
  };

  const fetchNext = useCallback(async () => {
    setView("loading");
    setLoadError(null);
    try {
      const res = await api.practice({ exclude: tally.recent.slice(-30) });
      setCurrent(res);
      setResult(null);
      setSubmit(null);
      setRejection(null);
      const secs = clockOverride() ?? res.clockSeconds;
      setDeadline(Date.now() + secs * 1000);
      setView("play");
      preloadUniverse(res.play.entityType).catch(() => {});
      topRef.current?.scrollIntoView({ block: "start" });
    } catch (err) {
      setLoadError(describeError(err));
    }
  }, [tally.recent]);

  async function send(choice: PlayChoice) {
    if (!current || busy.current) return;
    busy.current = true;
    setSubmit({ choice, pending: true, error: null });
    try {
      const res = await api.answer({
        questionId: current.play.id,
        entityId: choice.kind === "answer" ? choice.entityId : null,
        ...(choice.kind === "answer" ? {} : { outcome: choice.kind }),
        mode: "practice",
        playerId: getPlayerId(),
      });
      setResult(res.result);
      setSubmit(null);
      setView("result");
      update({
        ...tally,
        recent: [...tally.recent.filter((id) => id !== current.play.id), current.play.id],
        plays: tally.plays + 1,
        yards: tally.yards + res.result.yards,
      });
    } catch (err) {
      const refused = notApplicable(err);
      if (refused) {
        // Not an answer that fits: nothing was recorded, so the question stays open.
        rejections.current += 1;
        setRejection({ seq: rejections.current, name: refused.name ?? (choice.kind === "answer" ? choice.name : null) });
        setSubmit(null);
      } else setSubmit({ choice, pending: false, error: describeError(err) });
    } finally {
      busy.current = false;
    }
  }

  const avg = tally.plays ? tally.yards / tally.plays : 0;
  const secs = current ? (clockOverride() ?? current.clockSeconds) : 40;

  return (
    <div ref={topRef} className="scroll-mt-20">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-5xl leading-none font-black uppercase">Practice</h1>
          <p className="mt-1 text-sm text-muted">Endless questions from the whole bank. Doesn’t count toward your daily stats.</p>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-navy/70 px-4 py-3">
        <dl className="flex gap-6">
          <div>
            <dt className="text-xs font-semibold tracking-wider text-muted uppercase">Plays</dt>
            <dd className="font-display tabular text-3xl font-extrabold" data-testid="practice-plays">
              {tally.plays}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-semibold tracking-wider text-muted uppercase">Avg yards</dt>
            <dd className="font-display tabular text-3xl font-extrabold">{avg.toFixed(1)}</dd>
          </div>
        </dl>
        <label className="flex min-h-11 cursor-pointer items-center gap-3 text-sm font-semibold">
          Play clock
          <input
            type="checkbox"
            role="switch"
            className="peer sr-only"
            checked={tally.clock}
            onChange={(e) => update({ ...tally, clock: e.target.checked })}
          />
          <span
            aria-hidden="true"
            className="relative h-7 w-12 rounded-full bg-white/15 transition-colors peer-checked:bg-turf after:absolute after:top-1 after:left-1 after:h-5 after:w-5 after:rounded-full after:bg-chalk after:transition-transform peer-checked:after:translate-x-5 peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-amber"
          />
        </label>
      </div>

      <div className="mt-6">
        {loadError ? (
          <ErrorNote message={loadError} onRetry={fetchNext} />
        ) : view === "ready" ? (
          <div className="rounded-2xl border border-line bg-navy/70 p-6 text-center">
            <p className="text-muted">
              Warm up between daily games. Same rules: the rarer your right answer, the more yards it gains.
            </p>
            <Button variant="primary" className="mt-5 w-full sm:w-auto sm:px-10" onClick={fetchNext}>
              Start practice
            </Button>
          </div>
        ) : view === "loading" ? (
          <div className="space-y-3" aria-busy="true" aria-label="Loading the next question">
            <div className="h-5 w-40 animate-pulse rounded bg-white/10" />
            <div className="h-16 animate-pulse rounded-xl bg-white/[0.07]" />
            <div className="h-14 animate-pulse rounded-2xl bg-white/[0.07]" />
          </div>
        ) : view === "play" && current ? (
          <PlayCard
            key={current.play.id + (deadline ?? 0)}
            play={current.play}
            label="Practice"
            clock={tally.clock && deadline ? { deadline, seconds: secs } : null}
            pending={submit?.pending ?? false}
            submitted={submit?.choice ?? null}
            error={submit?.error ?? null}
            rejected={rejection}
            onSubmit={send}
            onRetry={() => submit && send(submit.choice)}
          />
        ) : view === "result" && current && result ? (
          <PlayResult play={current.play} result={result} label="Practice" nextLabel="Next question" onNext={fetchNext}>
            <div className="mt-6 border-t border-line pt-4">
              <h3 className="font-display text-lg font-bold tracking-wide text-muted uppercase">Every answer</h3>
              <AnswerList
                key={result.questionId} query={{ questionId: result.questionId, mode: "practice" }}
                result={result}
                hailMary={current.play.hailMary}
              />
            </div>
          </PlayResult>
        ) : null}
      </div>
    </div>
  );
}
