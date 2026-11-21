"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { MIN_QUERY_CHARS } from "@/lib/client/search-core";
import { preloadUniverse, searchUniverse, type Suggestion } from "@/lib/client/universe";
import type { EntityType } from "@/lib/types";

const PLACEHOLDER: Record<EntityType, string> = {
  player: "Search players",
  team: "Search teams",
  coach: "Search head coaches",
  college: "Search colleges",
};
const NOUN_PLURAL: Record<EntityType, string> = {
  player: "players",
  team: "teams",
  coach: "coaches",
  college: "colleges",
};

type LoadState = "loading" | "ready" | "error";

/**
 * Accessible answer combobox (ARIA 1.2 list autocomplete). Suggestions come
 * only from the universe for `entityType`; the player must pick one, free text
 * is never submitted.
 */
export function AnswerSearch({
  entityType,
  disabled,
  onSelect,
  autoFocus,
  initialQuery = "",
}: {
  entityType: EntityType;
  disabled?: boolean;
  onSelect: (s: Suggestion, query: string) => void;
  autoFocus?: boolean;
  initialQuery?: string;
}) {
  const id = useId();
  const listId = `${id}-list`;
  const hintId = `${id}-hint`;
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState(initialQuery);
  const [results, setResults] = useState<Suggestion[]>([]);
  const [resultsFor, setResultsFor] = useState("");
  const [active, setActive] = useState(-1);
  const [open, setOpen] = useState(false);
  const [load, setLoad] = useState<{ type: EntityType; state: LoadState }>({ type: entityType, state: "loading" });
  const [attempt, setAttempt] = useState(0);
  const seq = useRef(0);
  const pendingEnter = useRef(false);
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  });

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

  const runSearch = useCallback(
    (q: string) => {
      const n = ++seq.current;
      searchUniverse(entityType, q).then(
        (r) => {
          if (n !== seq.current) return;
          setResults(r);
          setResultsFor(q);
          setActive(r.length ? 0 : -1);
          if (pendingEnter.current) {
            pendingEnter.current = false;
            if (r[0]) {
              setOpen(false);
              onSelectRef.current(r[0], q);
            }
          }
        },
        () => {
          if (n === seq.current) setLoad({ type: entityType, state: "error" });
        },
      );
    },
    [entityType],
  );

  // Re-run the current query once the universe finishes loading.
  useEffect(() => {
    if (loadState === "ready" && query.trim().length >= MIN_QUERY_CHARS) runSearch(query);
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
  }, [open, results]);

  const enough = query.trim().replace(/\s+/g, "").length >= MIN_QUERY_CHARS;
  const showList = open && enough;
  const stale = resultsFor !== query;
  const visible = enough ? results : [];

  function onChange(value: string) {
    setQuery(value);
    setOpen(true);
    pendingEnter.current = false;
    if (value.trim().replace(/\s+/g, "").length >= MIN_QUERY_CHARS && loadState === "ready") runSearch(value);
    else {
      seq.current++;
      setResults([]);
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
      if (!showList) return;
      if (stale && loadState === "ready") pendingEnter.current = true;
      else if (visible.length) choose(Math.max(0, active));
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
    if (loadState === "loading") status = `Loading ${NOUN_PLURAL[entityType]}…`;
    else if (loadState === "error") status = "";
    else if (!stale && visible.length === 0) status = `No ${NOUN_PLURAL[entityType]} match “${query.trim()}”.`;
    else if (!stale) status = `${visible.length} suggestion${visible.length === 1 ? "" : "s"}. Use up and down to choose.`;
  }

  return (
    <div ref={wrapRef} className="relative scroll-mt-20">
      <label htmlFor={`${id}-input`} className="sr-only">
        Your answer: {PLACEHOLDER[entityType].toLowerCase()}
      </label>
      <div className="relative">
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
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="words"
          spellCheck={false}
          enterKeyHint="go"
          disabled={disabled}
          placeholder={`${PLACEHOLDER[entityType]}…`}
          value={query}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          onFocus={onFocus}
          onBlur={() => setOpen(false)}
          className="h-14 w-full rounded-2xl border border-white/15 bg-navy-2 pr-12 pl-12 text-lg text-chalk shadow-[0_8px_24px_-12px_rgba(0,0,0,0.8)] transition-colors outline-none placeholder:text-dim focus:border-amber/80 focus:bg-navy-3 focus-visible:outline-none disabled:opacity-60"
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
      <p id={hintId} className="mt-2 px-1 text-xs text-dim">
        Type at least {MIN_QUERY_CHARS} letters, then pick from the list.
      </p>

      <div
        className={`absolute inset-x-0 top-[3.75rem] z-20 overflow-hidden rounded-2xl border border-white/15 bg-navy-2 shadow-[0_24px_48px_-12px_rgba(0,0,0,0.85)] ${
          showList ? "" : "hidden"
        }`}
      >
        <ul ref={listRef} id={listId} role="listbox" aria-label={`Matching ${NOUN_PLURAL[entityType]}`} className="max-h-[22rem] overflow-y-auto overscroll-contain py-1">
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
                  {s.aka ? <span className="text-dim"> · “{s.aka}”</span> : null}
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
            Loading {NOUN_PLURAL[entityType]}…
          </p>
        ) : loadState === "error" ? (
          <div className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
            <span className="text-danger">Couldn’t load the {NOUN_PLURAL[entityType]} list.</span>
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
        ) : !stale && visible.length === 0 ? (
          <p className="px-4 py-4 text-sm text-muted">
            No {NOUN_PLURAL[entityType]} match “{query.trim()}”. Check the spelling or try a last name.
          </p>
        ) : null}
      </div>
      <p className="sr-only" role="status" aria-live="polite">
        {status}
      </p>
    </div>
  );
}
