import type { Metadata } from "next";
import { TIER_COLOR } from "@/components/Field";
import { ButtonLink, Card } from "@/components/ui";
import {
  DRIVE_RESULTS,
  DRIVE_START_YARD,
  HAIL_MARY_MIN_ANSWERS,
  HAIL_MARY_YARDS,
  MAX_YARDS_PER_PLAY,
  PLAY_CLOCK_SECONDS,
  PLAYS_PER_DRIVE,
  PRIOR_STRENGTH,
  TIERS,
  TOUCHDOWN_YARDS,
} from "@/lib/game";

export const metadata: Metadata = {
  title: "How to play",
  description: "Rules, yardage tiers and how Go Long grades your answers.",
};

export default function HowToPlayPage() {
  return (
    <article className="space-y-6">
      <header>
        <h1 className="font-display text-5xl leading-none font-black uppercase">How to play</h1>
        <p className="mt-2 text-muted">One drive a day. Everyone gets the same five prompts.</p>
      </header>

      <Card>
        <ol className="space-y-3 leading-relaxed">
          <Rule n={1}>
            Each play is an open prompt like “Name a player who caught a touchdown pass from Tom Brady.” Every prompt
            has at least 50 right answers, and some have thousands. Most ask for a player; now and then one asks for
            a head coach or a college. Type your answer and press Enter.
          </Rule>
          <Rule n={2}>
            Any correct answer gains yards. <strong>The rarer your answer among everyone who played, the more yards</strong>:
            from 1 for the answer everybody gives up to {MAX_YARDS_PER_PLAY} for a deep cut.
          </Rule>
          <Rule n={3}>
            A prompt with {HAIL_MARY_MIN_ANSWERS.toLocaleString("en-US")} or more answers says{" "}
            <strong>Hail Mary in play</strong>: one of its answers, and only one, is a secret Hail Mary. Name it and
            the play gains {HAIL_MARY_YARDS} yards, a touchdown from your own {DRIVE_START_YARD}.
          </Rule>
          <Rule n={4}>
            Nothing is suggested while you type, and you only find out whether an answer fits when you press Enter. If
            it doesn’t fit, the box shakes and you can try another while the clock runs. A small misspelling is
            corrected for you: press Enter again to lock it in.
          </Rule>
          <Rule n={5}>
            An expired {PLAY_CLOCK_SECONDS}-second play clock (delay of game) or taking a knee gains 0. The clock starts
            when the play appears and keeps running if you leave or reload.
          </Rule>
          <Rule n={6}>
            Your drive starts on your own {DRIVE_START_YARD}-yard line with {TOUCHDOWN_YARDS} yards to go. Gain{" "}
            {TOUCHDOWN_YARDS} or more over your {PLAYS_PER_DRIVE} plays and it’s a touchdown: that’s an average of{" "}
            {TOUCHDOWN_YARDS / PLAYS_PER_DRIVE} a play, not five perfect answers. A new game starts every midnight
            Eastern.
          </Rule>
        </ol>
      </Card>

      <section aria-labelledby="tiers">
        <h2 id="tiers" className="font-display text-2xl font-extrabold uppercase">
          Yardage tiers
        </h2>
        <div className="mt-3 overflow-hidden rounded-2xl border border-line">
          <table className="w-full text-left text-sm">
            <thead className="bg-navy-2 text-xs tracking-wider text-muted uppercase">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Play
                </th>
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Yards
                </th>
                <th scope="col" className="hidden px-4 py-2.5 font-semibold sm:table-cell">
                  What it means
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line bg-navy/60">
              {[...TIERS].reverse().map((t) => (
                <tr key={t.key}>
                  <th scope="row" className="px-4 py-3 font-semibold">
                    <span className="flex items-center gap-2.5">
                      <span className="h-3.5 w-3.5 shrink-0 rounded-[4px]" style={{ background: TIER_COLOR[t.key] }} aria-hidden="true" />
                      {t.label}
                    </span>
                    <span className="mt-0.5 block pl-6 text-xs font-normal text-muted sm:hidden">{t.blurb}</span>
                  </th>
                  <td className="tabular px-4 py-3 font-display text-lg font-bold">
                    {t.minYards === t.maxYards ? t.minYards : `${t.minYards}–${t.maxYards}`}
                  </td>
                  <td className="hidden px-4 py-3 text-muted sm:table-cell">{t.blurb}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="results">
        <h2 id="results" className="font-display text-2xl font-extrabold uppercase">
          How the drive ends
        </h2>
        <ul className="mt-3 grid gap-2 sm:grid-cols-2">
          {DRIVE_RESULTS.map((r, i) => ({ r, next: DRIVE_RESULTS[i + 1] }))
            .reverse()
            .map(({ r, next }) => (
              <li key={r.key} className="flex items-baseline justify-between gap-3 rounded-xl border border-line bg-navy/60 px-4 py-2.5">
                <span className={`font-semibold ${r.key === "touchdown" ? "text-blaze" : ""}`}>{r.label}</span>
                <span className="tabular text-sm text-muted">
                  {next ? `${r.minYards}–${next.minYards - 1} yards` : `${r.minYards}+ yards`}
                </span>
              </li>
            ))}
        </ul>
      </section>

      <section aria-labelledby="grading">
        <h2 id="grading" className="font-display text-2xl font-extrabold uppercase">
          How answers are graded
        </h2>
        <div className="mt-3 space-y-3 leading-relaxed text-chalk/90">
          <p>
            Correct answers come from league data, so every accepted answer is a real fact; the reveal after each play
            shows the proof. An answer that isn’t in that data for the prompt isn’t accepted, and it doesn’t cost you the
            play.
          </p>
          <p>
            Yards depend on <strong>rarity</strong>: the share of players whose answer was more common than yours. Give
            the most popular answer and you out-dug nobody (1 yard). Name someone almost nobody thinks of and you
            out-dug nearly everyone ({MAX_YARDS_PER_PLAY} yards).
          </p>
          <p>
            Before many people have answered a prompt, popularity is <em>estimated</em> from how well known each answer
            is on the web (Wikipedia and Wikidata signals plus on-field prominence). That estimate counts as{" "}
            {PRIOR_STRENGTH} virtual players, so real answers take over quickly: after {PRIOR_STRENGTH} real answers they
            carry half the weight, after 1,000 almost all of it. Each result tells you whether its numbers are
            estimated or based on real answers. You are graded against everyone who answered before you.
          </p>
        </div>
      </section>

      <div className="flex flex-wrap gap-3">
        <ButtonLink href="/" variant="primary">
          Play today’s game
        </ButtonLink>
        <ButtonLink href="/practice">Practice</ButtonLink>
      </div>
    </article>
  );
}

function Rule({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="font-display mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-turf text-base font-black">
        {n}
      </span>
      <span>{children}</span>
    </li>
  );
}
