"use client";

import { useEffect, useRef, useState } from "react";
import type { Suggestion } from "@/lib/client/universe";
import type { PlayPrompt } from "@/lib/types";
import { AnswerSearch } from "./AnswerSearch";
import { CATEGORY_LABEL } from "./format";
import { PlayClock } from "./PlayClock";
import { Button, ErrorNote } from "./ui";

export type PlayChoice =
  | { kind: "answer"; entityId: string; name: string; sub: string }
  | { kind: "timeout" }
  | { kind: "pass" };

/**
 * The server refused an answer as not applicable (a stale tab, or a rare miss
 * of the search filter). `seq` changes with every refusal; `name` is the entity
 * it refused, when known.
 */
export interface PlayRejection {
  seq: number;
  name: string | null;
}

export function PlayCard({
  play,
  label,
  clock,
  pending,
  submitted,
  error,
  rejected = null,
  onSubmit,
  onRetry,
}: {
  play: PlayPrompt;
  /** "Play 2 of 5" or "Practice". */
  label: string;
  clock: { deadline: number; seconds: number } | null;
  pending: boolean;
  /** The choice that was sent (pending or failed); locks the card. */
  submitted: PlayChoice | null;
  error: string | null;
  /** Set when the last submitted answer was refused: the card is open again and says so. */
  rejected?: PlayRejection | null;
  onSubmit: (choice: PlayChoice) => void;
  onRetry: () => void;
}) {
  const [selected, setSelected] = useState<Suggestion | null>(null);
  const [query, setQuery] = useState("");
  // A refusal puts the player back at an empty search box, with the warning under it.
  const [seenRejection, setSeenRejection] = useState(0);
  const [warnRejection, setWarnRejection] = useState(false);
  if (rejected && rejected.seq !== seenRejection) {
    setSeenRejection(rejected.seq);
    setWarnRejection(true);
    setSelected(null);
    setQuery("");
  }
  const [kneeArmed, setKneeArmed] = useState(false);
  const lockRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!kneeArmed) return;
    const t = window.setTimeout(() => setKneeArmed(false), 3500);
    return () => window.clearTimeout(t);
  }, [kneeArmed]);

  useEffect(() => {
    if (selected) lockRef.current?.focus({ preventScroll: true });
  }, [selected]);

  const locked = pending || submitted !== null;

  return (
    <section aria-labelledby="play-prompt" className="animate-rise">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs font-semibold tracking-wider uppercase">
          <span className="text-muted">{label}</span>
          <span className="rounded-full border border-turf-bright/30 bg-turf/25 px-2.5 py-1 text-turf-bright">
            {CATEGORY_LABEL[play.category]}
          </span>
          <span className="flex items-center gap-0.5" aria-label={`Difficulty ${play.difficulty} of 5`} role="img">
            {[1, 2, 3, 4, 5].map((d) => (
              <span key={d} className={`h-1.5 w-3 rounded-full ${d <= play.difficulty ? "bg-amber" : "bg-white/15"}`} />
            ))}
          </span>
        </div>
        {clock ? (
          <PlayClock
            deadline={clock.deadline}
            seconds={clock.seconds}
            frozen={locked}
            onExpire={() => {
              if (!locked) onSubmit({ kind: "timeout" });
            }}
          />
        ) : null}
      </div>
      <h2 id="play-prompt" className="mt-3 text-[1.45rem] leading-snug font-bold text-balance sm:text-[1.85rem]">
        {play.prompt}
      </h2>
      {play.note ? <p className="mt-1.5 text-sm text-muted">{play.note}</p> : null}

      <div className="mt-5">
        {submitted ? (
          <SubmittedState choice={submitted} pending={pending} error={error} onRetry={onRetry} />
        ) : selected ? (
          <div className="animate-fade rounded-2xl border border-amber/40 bg-navy-2 p-4 shadow-[0_8px_24px_-12px_rgba(0,0,0,0.8)]">
            <p className="text-xs font-semibold tracking-wider text-amber uppercase">Your answer</p>
            <p className="mt-1 text-xl font-bold">{selected.name}</p>
            <p className="text-sm text-muted">{selected.sub}</p>
            <div className="mt-4 flex gap-3">
              <Button
                ref={lockRef}
                variant="primary"
                className="flex-1"
                onClick={() => onSubmit({ kind: "answer", entityId: selected.id, name: selected.name, sub: selected.sub })}
              >
                Lock it in
              </Button>
              <Button variant="ghost" onClick={() => setSelected(null)}>
                Change
              </Button>
            </div>
          </div>
        ) : (
          <AnswerSearch
            key={`${play.id}:${rejected?.seq ?? 0}`}
            entityType={play.entityType}
            questionId={play.id}
            accept={play.accept}
            initialQuery={query}
            rejectedName={rejected && warnRejection ? rejected.name : undefined}
            autoFocus
            onSelect={(s, q) => {
              setQuery(q);
              setSelected(s);
              setWarnRejection(false);
            }}
          />
        )}
      </div>

      {!submitted ? (
        <div className="mt-6 flex justify-center">
          <button
            type="button"
            onClick={() => {
              if (kneeArmed) onSubmit({ kind: "pass" });
              else setKneeArmed(true);
            }}
            className={`min-h-11 rounded-full border px-5 text-sm font-semibold transition-colors ${
              kneeArmed
                ? "border-blaze/60 bg-blaze/15 text-blaze-soft"
                : "border-white/10 text-muted hover:border-white/25 hover:text-chalk"
            }`}
          >
            {kneeArmed ? "Tap again to take a knee (0 yards)" : "Take a knee"}
          </button>
        </div>
      ) : null}
    </section>
  );
}

function SubmittedState({
  choice,
  pending,
  error,
  onRetry,
}: {
  choice: PlayChoice;
  pending: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const title =
    choice.kind === "answer" ? choice.name : choice.kind === "timeout" ? "Delay of game" : "Taking a knee";
  return (
    <div className="rounded-2xl border border-white/10 bg-navy-2 p-4" aria-busy={pending}>
      <p className="text-xs font-semibold tracking-wider text-muted uppercase">
        {choice.kind === "answer" ? "Locked in" : "Play over"}
      </p>
      <p className="mt-1 text-xl font-bold">{title}</p>
      {choice.kind === "answer" ? <p className="text-sm text-muted">{choice.sub}</p> : null}
      {pending ? (
        <p className="mt-4 flex items-center gap-2 text-sm text-muted" role="status">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/20 border-t-amber" aria-hidden="true" />
          Spotting the ball…
        </p>
      ) : error ? (
        <ErrorNote className="mt-4" message={error} onRetry={onRetry} retryLabel="Send again" />
      ) : null}
    </div>
  );
}
