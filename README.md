# Go Long

A daily NFL trivia drive where the rarest correct answer gains the most yards.

Every day everyone gets the same five open-ended prompts ("Name a player who caught a
touchdown pass from Tom Brady", "Name a team that has never won a Super Bowl", "Name a
season in which the Chiefs made the playoffs"). Any correct answer moves the ball, but the
fewer people who gave your answer, the more yards it is worth. Five plays, up to 20 yards
each: a perfect drive goes 100 yards for a touchdown. Practice mode serves random prompts
from the whole bank.

A prompt asks for one of six kinds of answer: a player, a team, a head coach, a college, a
season or a Super Bowl. The daily game mixes them (at most two "name a player" plays a day).

## How a play is graded

Grading is relative to what players actually answer, with a web-obscurity estimate standing
in until enough people have played.

1. **Does it fit?** The player picks an entity (player, team, coach, college, season or Super
   Bowl) from a search box, so the answer is an exact id, never fuzzy text. Only answers that
   fit the question can be picked: the search box suggests nothing else, and typing a name that
   does not fit ("Tom Brady" for a Bengals question) shows a warning instead of a suggestion.
   The server checks again, and an answer outside the question's answer set (computed from
   league data) is refused with a "not an applicable answer" message without using up the play.
   Seasons and Super Bowls are found by typing the whole number ("2016", "51", "LI"), never by
   a prefix.
2. **How common is it?** For every accepted answer `a` of the question:

   ```
   share(a) = (count(a) + K * prior(a)) / (N + K)
   ```

   `count(a)` is how many players have given that answer, `N` is all correct answers given so
   far, `prior(a)` is the answer's estimated share before anyone has played (see below) and
   `K` is `PRIOR_STRENGTH` (100 virtual players). With no players the estimate decides
   everything; after 100 real answers it carries half the weight; after 1,000, under a tenth.
3. **How rare is that?** `rarity(a)` is the combined share of all answers that are *strictly
   more common* than `a`: the fraction of players you out-dug. The most popular answer has
   rarity 0; an answer almost nobody gives approaches 1.
4. **Yards.** An accepted answer gains `1 + round(19 * rarity)` yards (1 to 20). A pass or an
   expired play clock gains 0. A player is graded against everyone who answered before them,
   then their answer is added to the counts.

Using rarity rank rather than raw share keeps questions comparable: a question with 300
accepted answers does not hand out free points just because every share is small.

### The estimate (`prior`)

Each entity gets a fame score `z` (log10 of estimated annual English-Wikipedia pageviews) from
several independent web signals (Wikipedia pageviews, number of Wikipedia language editions,
Wikidata coverage) blended with on-field prominence from league data. Pageviews measure the whole
person, so for question priors a player's fame is his *playing fame*: web fame his on-field record
cannot explain (a head coach, an actor, an off-field story) is partly discounted, and players whose
fame is in line with their record are untouched:

```
z_play   = z - lam * max(0, z - z_field - margin)        lam 0.7, margin 0.5 (head coaches: 1.0, 0.25;
                                                         margin +0.4 for pre-1999 Hall of Famers)
w(a)     = 10 ** (0.9 * z_play(a)) * clamp(salience(a), 0.2, 6) ** 1.5
prior(a) = w(a) / sum of w over the question's answers
```

`z_field` is the fame the player's on-field record alone predicts. `salience` says how strongly
the answer is tied to the category (90 touchdown catches from a quarterback outranks 1). Search
suggestions are ordered by the whole-person `z`. Details live in `pipeline/` and `data/fame/`.

## Layout

```
src/lib/types.ts     contracts: data files, HTTP API
src/lib/game.ts      rules: yards, tiers, drive results, dates
src/lib/             grading, question bank access, storage
src/app/api/         HTTP API
src/app/             the game UI
data/bank/           generated question bank (manifest + shards)
data/universe/       generated entity universe (players, teams, coaches, colleges, seasons, Super Bowls)
data/fixtures/       small hand-checkable bank + universe used by tests and as a fallback
pipeline/            offline Python pipeline that generates data/ from nflverse + web signals
scripts/sync-data.mjs  copies the universe into public/ before dev and build
```

The server reads `data/bank` and `data/universe` when `data/bank/manifest.json` exists and
falls back to `data/fixtures` otherwise. The browser loads `/universe/*.json` for answer
search; those files never say which answers are correct. Each prompt carries a membership
filter for its own question (hashes of the accepted ids, without names, details or how common
each answer is), which is what lets the search box offer only answers that fit.

## Running it

```bash
npm install
npm run dev        # http://localhost:3000
npm test
npm run build
```

To work on the UI without the API, `NEXT_PUBLIC_MOCK_API=1 npm run dev` serves every API call from an
in-browser mock that grades against `data/fixtures/bank` (the mock is left out of normal builds).
End-to-end check of a full drive (mock API, Chromium via Playwright, screenshots in
`tests/e2e/screenshots/`): start the mock dev server, then `BASE_URL=http://localhost:3000 node tests/e2e/drive.e2e.mjs`.

To check a running server that uses the real API (local or deployed), play a full drive and a
practice question in a browser with `BASE_URL=https://your-site node tests/e2e/live-drive.e2e.mjs`.
It submits real answers, so they are counted like any player's.

Answer counts are stored in Upstash Redis when `KV_REST_API_URL` and `KV_REST_API_TOKEN`
(or `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN`) are set, and in process memory
otherwise. Every key is prefixed `gl:v1:`, so the database can be shared with another app.

## The daily game

The five questions for a date are computed from the bank alone (`src/lib/daily.ts`), so every
server agrees: only questions rated 70+ for quality, an easy-to-hard ramp, five different
families and family groups, a marquee opening play, a mix of answer types (at most two player
plays, two team plays, two season plays and one each of Super Bowls, coaches and colleges), and
no question repeated within 80 days. `data/bank/daily-overrides.json` pins specific days
(`{ "YYYY-MM-DD": [five question ids] }`), and `npm run daily:freeze` writes the computed
schedule into it so already-played days survive a bank rebuild.

## Deployment

The app deploys on Vercel as a standard Next.js project. Connect an Upstash Redis store to the
project (it provides the `KV_REST_API_*` variables) so answers persist; without one the game
still works and grades from the web-obscurity estimate alone.

## Regenerating the data

```bash
pip install -r pipeline/requirements.txt
cd pipeline
export NFL_CACHE_DIR=~/nfl-cache      # where downloads and the DuckDB file go
python -m nflq.download               # nflverse datasets
python -m nflq.preview --list         # question families
python -m nflq.preview td-from-qb     # inspect what a family generates
python -m nflq.build                  # writes data/bank and data/universe
```

Question ids and entity ids are stable across rebuilds, because stored answer counts are
keyed by them.

Go Long is an independent fan project and is not affiliated with the NFL or its teams.
Data: [nflverse](https://github.com/nflverse), Wikipedia and Wikidata.
