# Go Long

A daily NFL trivia drive where the rarest correct answer gains the most yards.

Every day everyone gets the same five open-ended prompts ("Name a player who caught a
touchdown pass from Tom Brady", "Name a player who has played for an NFC East team since 2000",
"Name a head coach who won a playoff game since the 1999 season"). Any correct answer moves the ball, but the
fewer people who gave your answer, the more yards it is worth. Five plays, up to 20 yards
each. The drive starts on your own 20: gain 80 yards in all (an average of 16 a play) and it
is a touchdown. Practice mode serves random prompts from the whole bank.

Every prompt has at least 50 accepted answers. A question with a handful ("Name a team that has
won the Super Bowl in the 2020s": five) leaves no room to go deep, so short lists are not asked at
all. That rules out teams and Super Bowls as answers (there are only 32 and 60 of them) and most
coach questions; the pipeline still knows those universes, but no question uses them. A prompt
asks for a player, a head coach or a college. "Name a player" is the heart of the game: at least
four of the five daily plays ask for a player. Player prompts go beyond plays on the field: stat
milestones with hundreds of names ("ran for 1,000 yards in a season"), careers ("a current player
who has played for three or more teams", "went undrafted"), and now and then a name game ("a
current player whose first name starts with J"), and big pools of 600 to 6,000 names ("scored a
touchdown since 2001", "played for an AFC North team since 2000", "played in the NFL in the
2010s", "a current NFL player", "drafted in the sixth round since 1980"). 81 questions have 1,000
or more answers, and each of those has a Hail Mary (below). Long answer lists are favoured: the more ways
there are to be right, the more room there is to go deep. No prompt
asks for a season or a year: those questions were taken out of the bank and the pipeline no
longer writes them.

## How a play is graded

Grading is relative to what players actually answer, with a web-obscurity estimate standing
in until enough people have played.

1. **Does it fit?** The player types an answer and presses Enter. Nothing is suggested while
   typing and nothing says whether a name fits before Enter. On Enter the text is matched
   against the universe of the question's answer type (players, teams, coaches, colleges or
   Super Bowls; `src/lib/client/search-core.ts`, `resolveEntry`):
   - a name in full ("Tom Brady", "Gronk"), or words that belong to one entity only ("Mahomes",
     "Patriots"), is an answer given. If it is in the question's answer set (computed from
     league data) it is graded; if not, the box shakes, the play stays open and the clock keeps
     running.
   - a near miss (a typo such as "Tom Brody", or a last name several players share) is
     corrected in place to the best-known name it could be, and the player presses Enter again
     to answer with it. The correction never looks at the question, so it gives nothing away.
   - text that names nobody shakes the box with a note to check the spelling.

   Super Bowls are named by the whole number ("51", "LI", or the year the game was played). The
   server checks every answer again and refuses one outside the answer set (HTTP 422) without
   using up the play.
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

### The Hail Mary

A question with 1,000 or more accepted answers (`HAIL_MARY_MIN_ANSWERS`) has exactly one Hail
Mary: a secret answer that gains `HAIL_MARY_YARDS` (80, a touchdown from the own 20) instead of
1-20 (`src/lib/scoring.ts`, `gradeAnswer`). The prompt says "Hail Mary in play" but never which
answer it is; the reveal does not mark it either, and the answer still counts toward everyone
else's shares like any other. Smaller questions never have one.

The pipeline chooses it (`pipeline/nflq/quality.py`, `hail_mary`): a hash of the question id picks
one of the answers whose prior rarity is between 0.70 and 0.95, a long shot a fan could still
think of ("caught a touchdown pass since 2001": Denzel Boston; "ran for a touchdown since 2001":
Odell Beckham Jr.), never one of the household names and never one of the deepest cuts. A rebuild
keeps a question's Hail Mary while it is still one of its answers. It lives in the shard
(`BankQuestion.hailMary`), never in the manifest or anything sent before the play.

### After the drive: every answer

Once a player's drive is over, each play in the summary's play by play opens to the full answer
list (`src/components/AnswerList.tsx`): the Hail Mary revealed on top, then every accepted answer
grouped by the tier it is worth now (Bomb, Deep Shot, Chunk Play, First Down, Checkdown, QB Sneak,
rarest first), with its share of players and yards, the player's own answer marked, and a search
box on long lists. Practice shows the same list under each result. It comes from
`GET /api/answers?questionId=&date=&playerId=` (practice: `?questionId=&mode=practice`, refused for the
live daily questions like practice itself)
(`src/lib/api/answers.ts`), which serves only that day's questions and answers 403 until that
player has finished the day's drive, so it never helps with a play still to come.

### How a drive ends

The drive starts on your own 20-yard line and the yards of the five plays add up (100 at most).
The result is where the ball ends up (`src/lib/game.ts`, `DRIVE_RESULTS`):

| total yards | ball on | result |
|---|---|---|
| 0-9 | own 20 to own 29 | Three and Out |
| 10-29 | own 30 to own 49 | Punt |
| 30-44 | midfield to their 36 | Crossed Midfield |
| 45-59 | their 35 to their 21 | Field Goal |
| 60-79 | their 20 to their 1 | Red Zone |
| 80 or more | end zone | Touchdown |

A touchdown therefore takes 80 yards over five plays, an average of 16 a play, not five perfect
20-yard answers. Yards past the goal line still count in the total that players are ranked by: a
Hail Mary is worth 80 by itself, so a drive can total more than 100 (day statistics keep totals up
to `MAX_DRIVE_YARDS`, five Hail Marys; the histogram's last bucket is "100 or more").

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
the answer is tied to the category (90 touchdown catches from a quarterback outranks 1). When typed
text could mean several entities, the whole-person `z` decides which is meant. Details live in `pipeline/` and `data/fame/`.

## Layout

```
src/lib/types.ts     contracts: data files, HTTP API
src/lib/game.ts      rules: yards, tiers, drive results, dates
src/lib/             grading, question bank access, storage
src/app/api/         HTTP API
src/app/             the game UI
data/bank/           generated question bank (manifest + shards)
data/universe/       generated entity universe (players, teams, coaches, colleges, Super Bowls)
data/fixtures/       small hand-checkable bank + universe used by tests and as a fallback
pipeline/            offline Python pipeline that generates data/ from nflverse + web signals
scripts/sync-data.mjs  copies the universe into public/ before dev and build
```

The server reads `data/bank` and `data/universe` when `data/bank/manifest.json` exists and
falls back to `data/fixtures` otherwise. The browser loads `/universe/*.json` for answer
answers; those files never say which answers are correct. Each prompt carries a membership
filter for its own question (hashes of the accepted ids, without names, details or how common
each answer is), which is what lets the page shake the box at once on an answer that does not
fit, without a round trip.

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
families and family groups, a marquee opening play, at least four "name a player" plays and at most
one play of another kind (a coach or a college: there are only a handful, so most days are five
player plays), a name game at most every
third day and never as the opener, and no question repeated within
80 days. `data/bank/daily-overrides.json` pins specific days
(`{ "YYYY-MM-DD": [five question ids] }`), and `npm run daily:freeze` writes the computed
schedule into it so already-played days survive a bank rebuild. When a pinned question is no
longer in the bank, the scheduler picks that play again by the usual rules around the day's other
pinned plays, which stay where they are; run `npm run daily:freeze` after the rebuild to write the
repaired days. A player who had already answered a replaced play keeps their result.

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
