"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { MIN_QUERY_CHARS, queryReady, searchMode } from "@/lib/client/search-core";
import { preloadUniverse, searchUniverse, type SearchOutcome, type Suggestion } from "@/lib/client/universe";
import type { EntityType } from "@/lib/types";

interface Copy {
  placeholder: string;
  /** "player" / "players". */
  one: string;
  many: string;
  hint: string;
  /** Shown after "No players match “xyz”." */
  noMatchHelp: string;
}

const PICK_HINT = `Type at least ${MIN_QUERY_CHARS} letters, then pick from the list.`;
const COPY: Record<EntityType, Copy> = {
  player: {
    placeholder: "Search players…",
    one: "player",
    many: "players",
    hint: PICK_HINT,
    noMatchHelp: "Check the spelling or try a last name.",
  },
  team: { placeholder: "Search teams…", one: "team", many: "teams", hint: PICK_HINT, noMatchHelp: "Check the spelling or try the nickname." },
  coach: {
    placeholder: "Search head coaches…",
    one: "coach",
    many: "coaches",
    hint: PICK_HINT,
    noMatchHelp: "Check the spelling or try a last name.",
  },
  college: { placeholder: "Search colleges…", one: "college", many: "colleges", hint: PICK_HINT, noMatchHelp: "Check the spelling." },
  season: {
    placeholder: "Type a season, like 2016",
    one: "season",
    many: "seasons",
    hint: "Type the full year, then pick it.",
    noMatchHelp: "Type the full year, like 2016.",
  },
  superbowl: {
    placeholder: "Type a Super Bowl number, like 51 or LI",
    one: "Super Bowl",
    many: "Super Bowls",
    hint: "Type the number (51 or LI) or the year it was played, then pick it.",
    noMatchHelp: "Type its number, like 51 or LI, or the year it was played.",
  },
};

type LoadState = "loading" | "ready" | "error";

const EMPTY: SearchOutcome = { results: [], blocked: [], blockedCount: 0, blockedExact: false };

/** A "this does not fit the question" message: `lead`, then `name` in bold, then `tail`. */
interface Warning {
  lead: string;
  name: string;
  tail: string;
}

const warningText = (w: Warning) => `${w.lead}${w.name}${w.tail}`;

/**
 * What to say when what the player typed matches entities that do not fit the
 * question. Null when nothing was left out.
 */
function blockedWarning(copy: Copy, query: string, outcome: SearchOutcome): Warning | null {
  const top = outcome.blocked[0];
  if (!top) return null;
  if (outcome.blockedExact || outcome.blockedCount === 1) {
    return { lead: "", name: top.name, tail: " isn’t an applicable answer for this question." };
  }
  const others = outcome.blockedCount - 1;
  return {
    lead: `“${query.trim()}” matches `,
    name: top.name,
    tail: ` and ${others.toLocaleString("en-US")} other ${others === 1 ? copy.one : copy.many}, but none of them fit this question.`,
  };
}

function WarningIcon({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={`h-5 w-5 shrink-0 text-amber ${className}`} fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3.5 L21.5 20 H2.5 Z" />
      <path d="M12 10 V14.5 M12 17.4 V17.5" />
    </svg>
  );
}

function WarningLine({ warning }: { warning: Warning }) {
  return (
    <span>
      {warning.lead}
      {warning.name ? <strong className="font-semibold text-chalk">{warning.name}</strong> : null}
      {warning.tail}
    </span>
  );
}

/**
 * Accessible answer combobox (ARIA 1.2 list autocomplete). Suggestions come
 * only from the universe for `entityType`, and only entities that fit the
 * question (`questionId` + `accept`, from the PlayPrompt) are listed. A name
 * that matches entities which do not fit gets a warning instead of options.
 * The player must pick an option; free text is never submitted.
 */
export function AnswerSearch({
  entityType,
  questionId,
  accept,
  disabled,
  onSelect,
  autoFocus,
  initialQuery = "",
  rejectedName,
}: {
  entityType: EntityType;
  /** PlayPrompt.id and PlayPrompt.accept: the search only offers entities that fit this question. */
  questionId: string;
  accept: string;
  disabled?: boolean;
  onSelect: (s: Suggestion, query: string) => void;
  autoFocus?: boolean;
  initialQuery?: string;
  /**
   * Set when the server refused the player's last pick as not applicable: the
   * name it refused (null if unknown). Shown as a warning until the player types.
   */
  rejectedName?: string | null;
}) {
  const id = useId();
  const listId = `${id}-list`;
  const hintId = `${id}-hint`;
  const copy = COPY[entityType];
  const mode = searchMode(entityType);
  const inputRef = useRef<HTMLInputElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState(initialQuery);
  const [outcome, setOutcome] = useState<SearchOutcome>(EMPTY);
  const [resultsFor, setResultsFor] = useState("");
  const [active, setActive] = useState(-1);
  const [open, setOpen] = useState(false);
  const [load, setLoad] = useState<{ type: EntityType; state: LoadState }>({ type: entityType, state: "loading" });
  const [attempt, setAttempt] = useState(0);
  /** The warning made prominent by Enter (or by a refusal from the server); stays until the query changes. */
  const [alert, setAlert] = useState<Warning | null>(() =>
    rejectedName === undefined
      ? null
      : rejectedName === null
        ? { lead: "That is not an applicable answer for this question. Pick another.", name: "", tail: "" }
        : { lead: "", name: rejectedName, tail: " is not an applicable answer for this question. Pick another." },
  );
  const seq = useRef(0);
  const pendingEnter = useRef(false);
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  });

  const loadState: LoadState = load.type === entityType ? load.state : "loading";
  // An old API response without a filter searches the whole universe; the server still decides.
  const scope = useMemo(() => (accept ? { questionId, accept } : undefined), [questionId, accept]);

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

  /**
   * Keep a warning on screen under the box (the suggestion list closes). With
   * `nudge`, for Enter on a name that does not fit, the box also shakes briefly.
   */
  const warn = useCallback(
    (warning: Warning, nudge: boolean) => {
      setAlert({ ...warning, tail: `${warning.tail} Try another ${copy.one}.` });
      setOpen(false);
      if (nudge && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        boxRef.current?.animate(
          [{ transform: "translateX(0)" }, { transform: "translateX(-7px)" }, { transform: "translateX(6px)" }, { transform: "translateX(-4px)" }, { transform: "translateX(0)" }],
          { duration: 320, easing: "ease-out" },
        );
      }
    },
    [copy.one],
  );

  const runSearch = useCallback(
    (q: string) => {
      const n = ++seq.current;
      searchUniverse(entityType, q, scope).then(
        (found) => {
          if (n !== seq.current) return;
          // The typed name is one entity that does not fit: do not preselect a different one.
          const guarded = found.blockedExact && !found.results[0]?.exact;
          setOutcome(found);
          setResultsFor(q);
          setActive(found.results.length && !guarded ? 0 : -1);
          if (pendingEnter.current) {
            pendingEnter.current = false;
            const warning = blockedWarning(copy, q, found);
            if (found.results[0] && !guarded) {
              setOpen(false);
              onSelectRef.current(found.results[0], q);
            } else if (warning) warn(warning, true);
          }
        },
        () => {
          if (n === seq.current) setLoad({ type: entityType, state: "error" });
        },
      );
    },
    [entityType, scope, copy, warn],
  );

  // Re-run the current query once the universe finishes loading.
  useEffect(() => {
    if (loadState === "ready" && queryReady(mode, query)) runSearch(query);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadState]);

  useEffect(() => {
    if (autoFocus) inputRef.current?.focus({ preventScroll: true });
  }, [autoFocus]);

  // Keep the suggestion list above the on-screen keyboard.
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv || !open) return;
    const fit = () => {
      const input = inputRef.current;
      const list = listRef.current;
      if (!input || !list) return;
      const bottom = input.getBoundingClientRect().bottom;
      const room = vv.height + vv.offsetTop - bottom - 16;
      list.style.maxHeight = `${Math.max(176, Math.min(room, 480))}px`;
    };
    fit();
    vv.addEventListener("resize", fit);
    vv.addEventListener("scroll", fit);
    window.addEventListener("scroll", fit, { passive: true });
    return () => {
      vv.removeEventListener("resize", fit);
      vv.removeEventListener("scroll", fit);
      window.removeEventListener("scroll", fit);
    };
  }, [open, outcome]);

  const enough = queryReady(mode, query);
  const showList = open && enough;
  const stale = resultsFor !== query;
  const visible = enough ? outcome.results : [];
  const settled = !stale && loadState === "ready";
  /** Why the typed name is not on offer, once the results for it are in. */
  const warning = settled && enough ? blockedWarning(copy, query, outcome) : null;
  /** The typed name is exactly one entity that does not fit (even if close matches that fit are listed). */
  const guarded = settled && outcome.blockedExact && !outcome.results[0]?.exact;
  const blockedOnly = warning !== null && visible.length === 0;
  /** Nothing to show yet (the first results for this query are on their way): no empty box. */
  const listEmpty = loadState === "ready" && stale && visible.length === 0;

  function onChange(value: string) {
    setQuery(value);
    setOpen(true);
    setAlert(null);
    pendingEnter.current = false;
    if (queryReady(mode, value) && loadState === "ready") runSearch(value);
    else {
      seq.current++;
      setOutcome(EMPTY);
      setResultsFor(value);
      setActive(-1);
    }
  }

  function choose(i: number) {
    const s = visible[i];
    if (!s) return;
    setOpen(false);
    onSelect(s, query);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      if (visible.length) setActive((a) => (a + 1) % visible.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (visible.length) setActive((a) => (a <= 0 ? visible.length - 1 : a - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!enough) return;
      if (stale && loadState === "ready") pendingEnter.current = open;
      else if (warning && (blockedOnly || (guarded && active < 0))) warn(warning, true);
      else if (showList && visible.length) choose(Math.max(0, active));
    } else if (e.key === "Escape") {
      if (open && enough) {
        e.preventDefault();
        setOpen(false);
      } else if (query) {
        e.preventDefault();
        onChange("");
      }
    }
  }

  // Keep the active option in view while arrowing.
  useEffect(() => {
    if (active < 0) return;
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  function onFocus() {
    setOpen(true);
    // On phones, lift the box to the top so the keyboard does not cover suggestions.
    if (window.matchMedia("(max-width: 639px)").matches) {
      window.setTimeout(() => wrapRef.current?.scrollIntoView({ block: "start", behavior: "smooth" }), 280);
    }
  }

  let status = "";
  if (showList) {
    if (loadState === "loading") status = `Loading ${copy.many}…`;
    else if (loadState === "error") status = "";
    else if (stale) status = "";
    else if (blockedOnly && warning) status = warningText(warning);
    else if (visible.length === 0) status = `No ${copy.many} match “${query.trim()}”.`;
    else status = `${visible.length} suggestion${visible.length === 1 ? "" : "s"}. Use up and down to choose.`;
  }

  return (
    <div ref={wrapRef} className="relative scroll-mt-20">
      <label htmlFor={`${id}-input`} className="sr-only">
        Your answer: {copy.placeholder.replace(/…$/, "").toLowerCase()}
      </label>
      <div ref={boxRef} className="relative">
        <svg
          viewBox="0 0 24 24"
          className="pointer-events-none absolute top-1/2 left-4 h-5 w-5 -translate-y-1/2 text-dim"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          aria-hidden="true"
        >
          <circle cx="11" cy="11" r="6.5" />
          <path d="M16 16 L20.5 20.5" />
        </svg>
        <input
          ref={inputRef}
          id={`${id}-input`}
          type="text"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList && active >= 0 && visible[active] ? `${id}-opt-${active}` : undefined}
          aria-describedby={hintId}
          aria-invalid={alert || blockedOnly ? true : undefined}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize={mode === "exact" ? "characters" : "words"}
          inputMode={entityType === "season" ? "numeric" : undefined}
          spellCheck={false}
          enterKeyHint="go"
          disabled={disabled}
          placeholder={copy.placeholder}
          value={query}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          onFocus={onFocus}
          onBlur={() => {
            // Leaving the box on a name that does not fit: the reason stays on screen.
            if (open && blockedOnly && warning) warn(warning, false);
            else setOpen(false);
          }}
          className={`h-14 w-full rounded-2xl border bg-navy-2 pr-12 pl-12 text-lg text-chalk shadow-[0_8px_24px_-12px_rgba(0,0,0,0.8)] transition-colors outline-none placeholder:text-dim focus:bg-navy-3 focus-visible:outline-none disabled:opacity-60 ${
            alert ? "border-amber/70 focus:border-amber" : "border-white/15 focus:border-amber/80"
          }`}
        />
        {query ? (
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              onChange("");
              inputRef.current?.focus();
            }}
            className="absolute top-1/2 right-1.5 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-xl text-dim hover:text-chalk"
            aria-label="Clear search"
          >
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
              <path d="M7 7 L17 17 M17 7 L7 17" />
            </svg>
          </button>
        ) : null}
      </div>
      {alert ? (
        <p
          id={hintId}
          role="alert"
          data-testid="answer-warning"
          className="mt-2 flex animate-fade items-start gap-2.5 rounded-xl border border-amber/45 bg-amber/10 px-3.5 py-3 text-sm leading-snug text-chalk/90"
        >
          <WarningIcon className="mt-px" />
          <WarningLine warning={alert} />
        </p>
      ) : (
        <p id={hintId} className="mt-2 px-1 text-xs text-dim">
          {copy.hint}
        </p>
      )}

      <div
        className={`absolute inset-x-0 top-[3.75rem] z-20 overflow-hidden rounded-2xl border border-white/15 bg-navy-2 shadow-[0_24px_48px_-12px_rgba(0,0,0,0.85)] ${
          showList && !listEmpty ? "" : "hidden"
        }`}
      >
        {warning && guarded && visible.length > 0 ? (
          <p data-testid="answer-not-applicable" className="flex items-start gap-2.5 border-b border-line bg-amber/[0.07] px-4 py-3 text-sm leading-snug text-muted">
            <WarningIcon className="mt-px" />
            <span>
              <WarningLine warning={warning} /> Close matches that do fit:
            </span>
          </p>
        ) : null}
        <ul ref={listRef} id={listId} role="listbox" aria-label={`Matching ${copy.many}`} className="max-h-[22rem] overflow-y-auto overscroll-contain py-1 empty:hidden">
          {visible.map((s, i) => (
            <li
              key={s.id}
              id={`${id}-opt-${i}`}
              data-index={i}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(i)}
              onMouseMove={() => i !== active && setActive(i)}
              className={`flex min-h-[3.25rem] cursor-pointer items-center justify-between gap-3 px-4 py-2 ${
                i === active ? "bg-white/[0.08]" : ""
              }`}
            >
              <span className="min-w-0">
                <span className="block truncate font-semibold text-chalk">{s.name}</span>
                <span className="block truncate text-sm text-muted">
                  {s.sub}
                  {/* A number that found a Super Bowl is not an alias worth showing next to its date and score. */}
                  {s.aka && mode === "prefix" ? <span className="text-dim"> · “{s.aka}”</span> : null}
                </span>
              </span>
              {i === active ? (
                <span className="hidden shrink-0 text-xs text-dim sm:block" aria-hidden="true">
                  Enter ↵
                </span>
              ) : null}
            </li>
          ))}
        </ul>
        {loadState === "loading" ? (
          <p className="flex items-center gap-2 px-4 py-4 text-sm text-muted">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/20 border-t-amber" aria-hidden="true" />
            Loading {copy.many}…
          </p>
        ) : loadState === "error" ? (
          <div className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
            <span className="text-danger">Couldn’t load the {copy.many} list.</span>
            <button
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                setLoad({ type: entityType, state: "loading" });
                setAttempt((a) => a + 1);
              }}
              className="min-h-11 rounded-lg px-3 font-semibold text-amber hover:bg-white/5"
            >
              Retry
            </button>
          </div>
        ) : blockedOnly && warning ? (
          <p data-testid="answer-not-applicable" className="flex items-start gap-2.5 bg-amber/[0.07] px-4 py-4 text-sm leading-snug text-muted">
            <WarningIcon className="mt-px" />
            <WarningLine warning={warning} />
          </p>
        ) : !stale && visible.length === 0 ? (
          <p className="px-4 py-4 text-sm text-muted">
            No {copy.many} match “{query.trim()}”. {copy.noMatchHelp}
          </p>
        ) : null}
      </div>
      <p className="sr-only" role="status" aria-live="polite">
        {status}
      </p>
    </div>
  );
}
