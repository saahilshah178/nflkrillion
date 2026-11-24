"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { preloadUniverse, resolveAnswer, type AnswerScope, type SearchEntity } from "@/lib/client/universe";
import type { EntityType } from "@/lib/types";

interface Copy {
  placeholder: string;
  /** Shown under the box until an answer is tried. */
  hint: string;
  /** Shown after Enter on text that names nothing in this universe. */
  unknown: string;
}

const COPY: Record<EntityType, Copy> = {
  player: {
    placeholder: "Type a player",
    hint: "Type a name and press Enter.",
    unknown: "No player by that name. Check the spelling.",
  },
  team: {
    placeholder: "Type a team",
    hint: "Type a team and press Enter.",
    unknown: "No team by that name. Check the spelling.",
  },
  coach: {
    placeholder: "Type a head coach",
    hint: "Type a name and press Enter.",
    unknown: "No head coach by that name. Check the spelling.",
  },
  college: {
    placeholder: "Type a college",
    hint: "Type a college and press Enter.",
    unknown: "No college by that name. Check the spelling.",
  },
  season: {
    placeholder: "Type a season, like 2016",
    hint: "Type the full year and press Enter.",
    unknown: "Type the full year, like 2016.",
  },
  superbowl: {
    placeholder: "Type a Super Bowl, like 51 or LI",
    hint: "Type the number (51 or LI) or the year it was played, and press Enter.",
    unknown: "Type its number, like 51 or LI, or the year it was played.",
  },
};

type LoadState = "loading" | "ready" | "error";
/** What the last Enter did, until the text changes. `wrong`: a real name that does not fit the question. */
type Feedback = { kind: "wrong"; name: string } | { kind: "unknown" } | { kind: "corrected"; text: string };

const SHAKE_MS = 420;

/**
 * The answer box: free text, submitted with Enter (or the button).
 *
 * Nothing is suggested or judged while the player types. On Enter the text is
 * resolved (lib/client/search-core.ts, resolveEntry):
 *  - it names something that fits the question: `onAnswer` gets that entity;
 *  - it names something that does not fit: the box shakes, nothing else is said;
 *  - it is a near miss of a known name (a typo, a last name several share): the
 *    text is corrected in place, and the player presses Enter again to answer
 *    with it;
 *  - it names nothing: the box shakes and says so.
 */
export function AnswerBox({
  entityType,
  questionId,
  accept,
  disabled,
  autoFocus,
  initialText = "",
  refused = false,
  onAnswer,
}: {
  entityType: EntityType;
  /** The question being answered and its accept filter (PlayPrompt.id / .accept). */
  questionId: string;
  accept: string;
  disabled?: boolean;
  autoFocus?: boolean;
  initialText?: string;
  /** The server just refused `initialText` as an answer: open with the same shake. */
  refused?: boolean;
  onAnswer: (entity: SearchEntity, typed: string) => void;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const inputRef = useRef<HTMLInputElement>(null);
  const boxRef = useRef<HTMLFormElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [text, setText] = useState(initialText);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [shaking, setShaking] = useState(refused);
  const [attempts, setAttempts] = useState(0);
  const [busy, setBusy] = useState(false);
  const [load, setLoad] = useState<{ type: EntityType; state: LoadState }>({ type: entityType, state: "loading" });
  const [attempt, setAttempt] = useState(0);
  const seq = useRef(0);
  const copy = COPY[entityType];
  const scope = useMemo<AnswerScope | undefined>(
    () => (accept ? { questionId, accept } : undefined),
    [questionId, accept],
  );

  const loadState: LoadState = load.type === entityType ? load.state : "loading";

  useEffect(() => {
    let live = true;
    preloadUniverse(entityType).then(
      () => live && setLoad({ type: entityType, state: "ready" }),
      () => live && setLoad({ type: entityType, state: "error" }),
    );
    return () => {
      live = false;
    };
  }, [entityType, attempt]);

  /** The motion of a shake; the colour flash (`shaking`) is all there is under reduced motion. */
  const wobble = useCallback(() => {
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      boxRef.current?.animate(
        [
          { transform: "translateX(0)" },
          { transform: "translateX(-9px)" },
          { transform: "translateX(8px)" },
          { transform: "translateX(-6px)" },
          { transform: "translateX(5px)" },
          { transform: "translateX(-2px)" },
          { transform: "translateX(0)" },
        ],
        { duration: SHAKE_MS, easing: "ease-out" },
      );
    }
    // Typing next replaces the answer that did not work.
    inputRef.current?.select();
  }, []);

  /** Shake the box: the answer given names nothing, or nothing that fits. */
  const shake = useCallback(() => {
    setShaking(true);
    window.setTimeout(() => setShaking(false), SHAKE_MS + 200);
    wobble();
  }, [wobble]);

  useEffect(() => {
    if (autoFocus) inputRef.current?.focus({ preventScroll: true });
    if (!refused) return;
    // Opened on a refusal from the server: `shaking` starts true, so only the motion is left to do.
    wobble();
    const t = window.setTimeout(() => setShaking(false), SHAKE_MS + 200);
    return () => window.clearTimeout(t);
    // Only on mount: a refusal remounts the box.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submit() {
    const typed = text.trim();
    if (!typed || busy || disabled) return;
    const n = ++seq.current;
    setBusy(true);
    try {
      const outcome = await resolveAnswer(entityType, typed, scope);
      if (n !== seq.current) return;
      setAttempts((a) => a + 1);
      if (outcome.kind === "named" && outcome.answer) {
        onAnswer(outcome.answer, typed);
      } else if (outcome.kind === "named") {
        setFeedback({ kind: "wrong", name: outcome.named.name });
        shake();
      } else if (outcome.kind === "corrected") {
        setText(outcome.text);
        setFeedback({ kind: "corrected", text: outcome.text });
      } else {
        setFeedback({ kind: "unknown" });
        shake();
      }
    } catch {
      if (n === seq.current) setLoad({ type: entityType, state: "error" });
    } finally {
      if (n === seq.current) setBusy(false);
    }
  }

  function onChange(value: string) {
    seq.current++;
    setBusy(false);
    setText(value);
    setFeedback(null);
  }

  function onFocus() {
    // On phones, lift the box to the top so the keyboard does not cover it.
    if (window.matchMedia("(max-width: 639px)").matches) {
      window.setTimeout(() => wrapRef.current?.scrollIntoView({ block: "start", behavior: "smooth" }), 280);
    }
  }

  const hint =
    feedback?.kind === "unknown"
      ? copy.unknown
      : feedback?.kind === "corrected"
        ? "Did you mean this? Press Enter again to lock it in."
        : copy.hint;
  // Screen readers get in words what the shake says; nothing here is known before Enter.
  const status =
    feedback?.kind === "wrong"
      ? `${feedback.name} is not an answer to this question. Try another.`
      : feedback?.kind === "corrected"
        ? `Changed to ${feedback.text}. Press Enter again to answer.`
        : feedback?.kind === "unknown"
          ? copy.unknown
          : "";

  return (
    <div ref={wrapRef} className="scroll-mt-20" data-testid="answer-box" data-feedback={feedback?.kind ?? ""} data-attempts={attempts}>
      <form
        ref={boxRef}
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        className="flex gap-2"
      >
        <label htmlFor={`${id}-input`} className="sr-only">
          Your answer
        </label>
        <div className="relative min-w-0 flex-1">
          <input
            ref={inputRef}
            id={`${id}-input`}
            type="text"
            aria-describedby={hintId}
            aria-invalid={feedback?.kind === "wrong" || feedback?.kind === "unknown" || undefined}
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="words"
            spellCheck={false}
            enterKeyHint="go"
            inputMode={entityType === "season" ? "numeric" : undefined}
            disabled={disabled}
            placeholder={copy.placeholder}
            value={text}
            onChange={(e) => onChange(e.target.value)}
            onFocus={onFocus}
            onKeyDown={(e) => {
              if (e.key === "Escape" && text) {
                e.preventDefault();
                onChange("");
              }
            }}
            className={`h-14 w-full rounded-2xl border bg-navy-2 pr-12 pl-4 text-lg shadow-[0_8px_24px_-12px_rgba(0,0,0,0.8)] transition-colors outline-none placeholder:text-dim focus:bg-navy-3 focus-visible:outline-none disabled:opacity-60 ${
              shaking
                ? "border-danger text-danger"
                : feedback?.kind === "corrected"
                  ? "border-amber/80 text-amber"
                  : "border-white/15 text-chalk focus:border-amber/80"
            }`}
          />
          {text ? (
            <button
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                onChange("");
                inputRef.current?.focus();
              }}
              className="absolute top-1/2 right-1.5 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-xl text-dim hover:text-chalk"
              aria-label="Clear answer"
            >
              <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
                <path d="M7 7 L17 17 M17 7 L7 17" />
              </svg>
            </button>
          ) : null}
        </div>
        <button
          type="submit"
          disabled={disabled || !text.trim()}
          onMouseDown={(e) => e.preventDefault()}
          aria-label="Submit answer"
          className="flex h-14 shrink-0 items-center justify-center gap-2 rounded-2xl bg-blaze px-4 text-base font-bold text-white shadow-[0_10px_30px_-10px_rgba(255,91,20,0.7)] transition-[background-color,transform] hover:bg-blaze-soft active:translate-y-px disabled:cursor-not-allowed disabled:bg-blaze/40 disabled:shadow-none sm:px-5"
        >
          {busy ? (
            <span className="h-5 w-5 animate-spin rounded-full border-2 border-white/30 border-t-white" aria-hidden="true" />
          ) : (
            <>
              <span className="hidden sm:inline">Enter</span>
              <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M19 6 V11 a3 3 0 0 1 -3 3 H6" />
                <path d="M10 10 L6 14 L10 18" />
              </svg>
            </>
          )}
        </button>
      </form>

      {loadState === "error" ? (
        <div className="mt-2 flex items-center justify-between gap-3 px-1 text-sm">
          <span className="text-danger">Couldn’t load the answer list.</span>
          <button
            type="button"
            onClick={() => {
              setLoad({ type: entityType, state: "loading" });
              setAttempt((a) => a + 1);
            }}
            className="min-h-11 rounded-lg px-3 font-semibold text-amber hover:bg-white/5"
          >
            Retry
          </button>
        </div>
      ) : null}
      <p id={hintId} className={`mt-2 px-1 text-xs ${feedback && feedback.kind !== "wrong" ? "text-amber" : "text-dim"}`}>
        {hint}
      </p>
      <p className="sr-only" role="status" aria-live="polite">
        {status}
      </p>
    </div>
  );
}
