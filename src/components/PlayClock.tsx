"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Stadium-style play clock. Counts down to an absolute `deadline` (ms since
 * epoch) so it cannot be reset by re-rendering or reloading, turns urgent in
 * the last ten seconds and calls `onExpire` once when it hits zero.
 */
export function PlayClock({
  deadline,
  seconds,
  frozen,
  onExpire,
}: {
  deadline: number;
  seconds: number;
  /** Stop ticking (answer submitted / pending). */
  frozen: boolean;
  onExpire: () => void;
}) {
  const [now, setNow] = useState(() => Date.now());
  const expired = useRef(false);
  const onExpireRef = useRef(onExpire);
  useEffect(() => {
    onExpireRef.current = onExpire;
  });

  useEffect(() => {
    if (frozen) return;
    const tick = () => {
      const t = Date.now();
      setNow(t);
      if (t >= deadline && !expired.current) {
        expired.current = true;
        onExpireRef.current();
      }
    };
    tick();
    const id = window.setInterval(tick, 200);
    const onVisible = () => document.visibilityState === "visible" && tick();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [deadline, frozen]);

  const msLeft = Math.max(0, deadline - now);
  const left = Math.ceil(msLeft / 1000);
  const urgent = left <= 10;
  const fraction = Math.max(0, Math.min(1, msLeft / (seconds * 1000)));

  return (
    <div className="flex flex-col items-end" role="timer" aria-label={`Play clock: ${left} seconds left`}>
      <div
        className={`relative flex h-14 w-[5.25rem] items-center justify-center rounded-xl border bg-black shadow-[inset_0_2px_12px_rgba(0,0,0,0.8)] ${
          urgent ? "border-blaze/70" : "border-white/15"
        }`}
      >
        <span
          aria-hidden="true"
          className={`font-display tabular text-[2.6rem] leading-none font-extrabold tracking-wider ${
            urgent ? "text-blaze [text-shadow:0_0_14px_rgba(255,91,20,0.75)]" : "text-amber [text-shadow:0_0_10px_rgba(255,182,39,0.45)]"
          } ${urgent && !frozen && left > 0 ? "animate-pulse-clock" : ""}`}
        >
          {String(left).padStart(2, "0")}
        </span>
      </div>
      <div className="mt-1.5 h-1 w-[5.25rem] overflow-hidden rounded-full bg-white/10" aria-hidden="true">
        <div
          className={`h-full origin-left rounded-full ${urgent ? "bg-blaze" : "bg-amber"}`}
          style={{ transform: `scaleX(${fraction})`, transition: frozen ? "none" : "transform 200ms linear" }}
        />
      </div>
      <span className="sr-only" aria-live="polite">
        {left === 10 ? "Ten seconds left" : left === 0 ? "Time is up" : ""}
      </span>
    </div>
  );
}
