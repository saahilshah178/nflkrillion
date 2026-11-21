import { MAX_YARDS_PER_PLAY, PLAY_CLOCK_SECONDS, PLAYS_PER_DRIVE } from "@/lib/game";

/** One-paragraph rules with a tiny worked example. Server-safe. */
export function HowItWorks() {
  return (
    <div>
      <p className="text-center leading-relaxed text-chalk/90 sm:text-lg">
        Five prompts. Name any right answer to move the ball, but{" "}
        <strong className="font-semibold text-chalk">the fewer players who think of it, the more yards it gains</strong>{" "}
        (up to {MAX_YARDS_PER_PLAY}). {PLAYS_PER_DRIVE} plays from your own goal line: a perfect drive is a touchdown.
        You get {PLAY_CLOCK_SECONDS} seconds a play.
      </p>
      <div className="mt-5 rounded-2xl border border-line bg-navy/70 p-4">
        <p className="text-xs font-semibold tracking-wider text-muted uppercase">
          Example: name a player who caught a TD pass from Tom Brady
        </p>
        <ul className="mt-3 space-y-2.5">
          <ExampleRow name="Rob Gronkowski" note="everyone says him" yards={2} color="var(--color-tier-sneak)" />
          <ExampleRow name="Julian Edelman" note="a solid call" yards={9} color="var(--color-tier-first-down)" />
          <ExampleRow name="Chris Hogan" note="a deep pull" yards={18} color="var(--color-tier-deep-shot)" />
        </ul>
      </div>
    </div>
  );
}

function ExampleRow({ name, note, yards, color }: { name: string; note: string; yards: number; color: string }) {
  return (
    <li className="flex items-center gap-3">
      <span className="min-w-0 flex-1">
        <span className="font-semibold">{name}</span> <span className="text-sm text-muted">· {note}</span>
      </span>
      <span className="h-2 w-24 overflow-hidden rounded-full bg-white/10 sm:w-36" aria-hidden="true">
        <span className="block h-full rounded-full" style={{ width: `${(yards / MAX_YARDS_PER_PLAY) * 100}%`, background: color }} />
      </span>
      <span className="font-display tabular w-10 text-right text-xl font-extrabold">+{yards}</span>
    </li>
  );
}
