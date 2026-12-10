"use client";

import { useEffect, useState } from "react";
import type { PlayPrompt } from "@/lib/types";
import { AnswerBox } from "./AnswerBox";
import { CATEGORY_LABEL } from "./format";
import { PlayClock } from "./PlayClock";
import { ErrorNote } from "./ui";

export type PlayChoice =
  | { kind: "answer"; entityId: string; name: string; sub: string }
  | { kind: "timeout" }
  | { kind: "pass" };

/**
 * The server refused an answer as not applicable (a stale tab, or a rare miss
 * of the accept filter). `seq` changes with every refusal; `name` is the entity
 * it refused, when known. The card reopens with the answer box shaking.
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
  // What was typed for the answer being sent; a refusal brings it back into the box.
  const [typed, setTyped] = useState("");
  const [kneeArmed, setKneeArmed] = useState(false);

  useEffect(() => {
    if (!kneeArmed) return;
    const t = window.setTimeout(() => setKneeArmed(false), 3500);
    return () => window.clearTimeout(t);
  }, [kneeArmed]);

  const locked = pending || submitted !== null;

  return (
    <section aria-labelledby="play-prompt" className="animate-rise">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs font-semibold tracking-wider uppercase">
          <span className="text-muted">{label}</span>
          <span className="rounded-full border border-turf-bright/30 bg-turf/25 px-2.5 py-1 text-turf-bright">
            {CATEGORY_LABEL[play.category]}
          </span>
          {play.hailMary ? (
            <span
              className="rounded-full border px-2.5 py-1"
              style={{
                color: "var(--color-tier-hail-mary)",
                borderColor: "color-mix(in srgb, var(--color-tier-hail-mary) 40%, transparent)",
              }}
              title="One secret answer to this question is a Hail Mary: name it and the play goes for a touchdown."
            >
              Hail Mary in play
            </span>
          ) : null}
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
      {play.hailMary ? (
        <p className="mt-1.5 text-sm" style={{ color: "var(--color-tier-hail-mary)" }}>
          One of the answers is a secret Hail Mary: name it and the play goes for a touchdown.
        </p>
      ) : null}

      <div className="mt-5">
        {submitted ? (
          <SubmittedState choice={submitted} pending={pending} error={error} onRetry={onRetry} />
        ) : (
          <AnswerBox
            key={`${play.id}:${rejected?.seq ?? 0}`}
            entityType={play.entityType}
            questionId={play.id}
            accept={play.accept}
            initialText={rejected ? typed : ""}
            refused={rejected !== null}
            autoFocus
            onAnswer={(entity, text) => {
              setTyped(text);
              onSubmit({ kind: "answer", entityId: entity.id, name: entity.name, sub: entity.sub });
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
