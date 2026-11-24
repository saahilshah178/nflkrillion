import { DRIVE_START_YARD, MAX_YARDS_PER_PLAY, PLAY_CLOCK_SECONDS, PLAYS_PER_DRIVE, TOUCHDOWN_YARDS } from "@/lib/game";

/** One-paragraph rules with a tiny worked example. Server-safe. */
export function HowItWorks() {
  return (
    <div>
      <p className="text-center leading-relaxed text-chalk/90 sm:text-lg">
        Five prompts: name a player, a team, a coach, a college, a season or a Super Bowl. Any right answer moves the
        ball, but{" "}
        <strong className="font-semibold text-chalk">the fewer players who think of it, the more yards it gains</strong>{" "}
        (up to {MAX_YARDS_PER_PLAY}). You start on your own {DRIVE_START_YARD} with {PLAYS_PER_DRIVE} plays: gain{" "}
        {TOUCHDOWN_YARDS} yards in all for a touchdown.
        You get {PLAY_CLOCK_SECONDS} seconds a play. Type an answer and press Enter: if it doesn’t fit, the box shakes
        and you can try another.
      </p>
      <div className="mt-5 rounded-2xl border border-line bg-navy/70 p-4">
        <p className="text-xs font-semibold tracking-wider text-muted uppercase">
          Example: name a player who caught a TD pass from Tom Brady
        </p>
        <ul className="mt-3 space-y-2.5">
          <ExampleRow name="Rob Gronkowski" note="everyone’s pick" yards={2} color="var(--color-tier-sneak)" />
          <ExampleRow name="Julian Edelman" note="solid call" yards={9} color="var(--color-tier-first-down)" />
          <ExampleRow name="Chris Hogan" note="deep pull" yards={18} color="var(--color-tier-deep-shot)" />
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
      <span className="h-2 w-16 overflow-hidden rounded-full bg-white/10 sm:w-36" aria-hidden="true">
        <span className="block h-full rounded-full" style={{ width: `${(yards / MAX_YARDS_PER_PLAY) * 100}%`, background: color }} />
      </span>
      <span className="font-display tabular w-10 text-right text-xl font-extrabold">+{yards}</span>
    </li>
  );
}
