# Go Long data pipeline

Offline Python that turns nflverse data plus web-fame signals into the files the game serves:

```
data/universe/players.json  teams.json  coaches.json  colleges.json
              superbowls.json                                          (search universe)
data/bank/manifest.json     data/bank/shards/<n>.json                  (question bank)
```

Shapes are defined in `src/lib/types.ts` (`PlayerUniverseFile`, `SimpleUniverseFile`,
`BankManifestFile`, `BankShardFile`, `BankQuestion`).

## Running

```bash
pip install -r requirements.txt pytest
cd pipeline
export NFL_CACHE_DIR=~/nfl-cache
python -m nflq.download                 # nflverse files -> $NFL_CACHE_DIR/raw
python -m nflq.preview --list           # registered families
python -m nflq.preview team-qb-starters # what a family generates (before priors)
python -m nflq.build                    # -> data/bank, data/universe, then validation
python -m nflq.build -v --only team-qb-starters --out /tmp/golong   # one family, per-question log
python -m nflq.validate                 # validate data/ again (add --no-db to skip ground truth)
python -m pytest -q tests               # unit tests; end-to-end tests need the database
```

`nflq.build` exits non-zero when a family raises (use `--skip-broken` to drop it instead), when
two drafts share a question id, or when validation fails. Nothing is written on a build error.

## Stages

1. **Database** (`core.build_db`, once): nflverse CSV/parquet -> DuckDB. Draft picks whose ids do
   not join to `players` are matched by name + draft year + college + position + career span
   (`core.match_draft_pids`); every pick who played an NFL game has a pid. `core.connect()`
   applies the same fix in memory to a database built before the fix existed.
2. **Universes** (`nflq/universe.py`): every `players` row plus curated pre-1974 legends
   (`pipeline/curated/legends.json`, ids `x-<slug>`), the 32 teams, and coaches / colleges when
   `nflq.coaches` / `nflq.colleges` exist (skipped otherwise). Display names are cleaned
   ("Kenneth Murray, Jr." -> "Kenneth Murray Jr.") or, for a few players known by another name,
   replaced by `pipeline/curated/display_names.json` ("Mike Vick" -> "Michael Vick"; the same name
   is used in prompts through `ctx.players` / `ctx.name`). `alt` = the replaced nflverse name,
   `data/fame/aliases.json`, the nflverse football name when it differs, a dropped generational
   suffix ("Ted Ginn" -> "Ted Ginn Jr.") and the draft-table spelling when it differs ("Pat
   Johnson" was drafted as "Patrick Johnson"), unless that is a clearly more famous player's
   name. Rows are sorted by fame, then id.
   One more universe comes from the curated Super Bowl table (`nflq/superbowls.py`,
   `pipeline/curated/super_bowls.json`): **Super Bowls** (id "sb-51", name "Super Bowl LI",
   subtitle "Feb 5, 2017 · Patriots 34, Falcons 28 (OT)", alternates "Super Bowl 51" and "2017
   Super Bowl"). The answer box matches it on the number alone (exact, never a prefix), so the
   alternates are the ways to type one. There is no season universe: questions whose answer is a
   season or a year ("Name a season in which ...") were retired, and a draft with
   `entity_type="season"` is rejected. The coach universe also gets every Super Bowl head
   coach the games table does not know (Lombardi, Noll, Walsh ...), and a 1999+ coach whose
   Super Bowls came earlier says so in his subtitle ("Head coach, 1999 (NO); Super Bowl XX (Bears)").
3. **Fame** (`nflq/fame_table.py`): one `z` per entity on the scale log10(annual English Wikipedia
   pageviews). Taken from `data/fame/{players,teams,coaches,colleges}.csv` when the entity is
   there; otherwise an on-field estimate on the same scale (per entity, so a pid missing from the
   CSV falls back). `fame` (0-99, search ordering only) = `clamp(round(16.5 * (z - 1)), 0, 99)`,
   from the whole-person `z`. Players with a `z_field` in `players.csv` also get a playing fame
   `z_play` (below), which question priors, difficulty and quality use instead of `z`.
   Super Bowls fade with age (`fame_table.super_bowl_z`: the latest 6.3, minus 0.02 a game; the
   slope is what Wikipedia readership shows on a sample of "Super Bowl <n>" articles, the level is
   set so the difficulty rating reads sensibly). Super Bowl coaches from before 1999 take a hand-set `z` from
   `pipeline/curated/legend_coaches.json`.
4. **Families** (`nflq/families/*.py`) yield `QuestionDraft`s. See "Adding a family".
5. **Hard checks** drop a draft with a logged reason: empty prompt, < 50 or > 6,500 answers
   (`quality.MIN_ANSWERS`, `MAX_ANSWERS`; drafts under 50 are summed up per family in the log,
   listed one by one with `-v`),
   duplicate answer ids, ids missing from the universe of its entity type, an `anchor` that is not
   a player in the universe. Duplicate question
   ids across drafts are a build error. Drafts with identical answer sets (same entity type)
   keep only the higher-quality one (ties: smaller id). Among teams and Super Bowls two
   unrelated questions can share an answer set by chance (two quarterbacks who beat the same six
   teams), so there only drafts of the same family about the same anchor are merged.
6. **Priors, difficulty, quality** (below), the **Hail Mary** of a question with 1,000+ answers
   (`quality.hail_mary`: one answer, drawn by a hash of the question id from those with prior
   rarity 0.70-0.95, and kept from the previous build in the output folder while it is still an
   answer), then **output**: answers sorted by prior descending
   (ties by id); shards are contiguous chunks of the sorted question ids, at most 140 per shard;
   compact JSON. `version` is a hash of the content and is shared by the bank and universe files;
   `generatedAt` is kept from the previous manifest when the version is unchanged, so an
   unchanged rebuild is byte-identical (`SOURCE_DATE_EPOCH` pins it otherwise). The build logs
   question ids removed or re-worded since the previous build, because production answer counts
   are keyed by question id.
7. **Validation** (`nflq/validate.py`, also run by the build): exact key sets and types for
   every file, every answer id in the right universe, priors >= 1 summing to 1,000,000 +- n,
   sorted answers, manifest <-> shard consistency (no answers in the manifest), clean names,
   one version across files, plus ground-truth spot checks (membership, exact answer sets
   recomputed from the database, top answer). A spot check whose question is not in the bank
   is reported as skipped.

## Data coverage

Answer sets must be exactly right, so every prompt or note states the seasons its data covers
(full rules in the `nflq/core.py` docstring):

* Super Bowl history (families `sb-*`) is not limited by the database: it comes from the curated
  table of all sixty games (winner, loser, score, date, site, MVP, head coaches), which
  `tests/test_superbowls.py` checks against the games table for 1999 onwards and against the
  curated MVP and starting-quarterback lists game by game. A franchise carries its history
  (the Colts' win as Baltimore) and "in the 1980s" means the game was played in that decade;
  notes say so.
* `games.csv` gets a final score hours before that game's play-by-play and weekly stats are
  published. `core.build_db` leaves such a game out (and logs it), so every table describes the
  same games and a note never claims a week the statistics do not fully cover.
* `games` (schedule, scores, starting quarterbacks, coaches) is complete from 1999: questions
  built only on it say "since 1999".
* `pbp`, `stats_week`, `stats_season` and `stats_post` miss three regular-season games
  (`core.MISSING_STATS_GAMES`: `1999_01_BAL_STL`, `2000_03_SD_KC`, `2000_06_BUF_MIA`), so
  every question built on them filters `season >= FIRST_COMPLETE_STATS_SEASON` (2001) and says
  "since 2001" (`_common.SINCE`; never a literal year). Exception:
  `big-game-tds` covers Super Bowls and conference title games only, all present from 1999.
  Building `x_gap_players` asserts that no other game is missing and that the missing ones are
  regular-season games.
* A player-anchored stats / play-by-play question ("caught a touchdown pass from Tom Brady") is
  unscoped only when every game of the anchor's career is present (`_common.stats_complete`):
  first season 2001 or later, or first season 1999/2000 and never with the 1999 Rams or Ravens
  or the 2000 Chargers, Chiefs, Bills or Dolphins (any roster listing or `stats_week` row). Then
  every play he was part of is counted, whoever was on the other side. Other anchors get
  "... since 2001" with plays from 2001 only, under the scoped form's thresholds.
* The current season is in progress: a note whose span includes it says how far the data goes,
  computed from `games` ("Regular season and playoffs, 1999 through Week 11 of 2026";
  `_common.to_now`). Questions that stop at the last full season say "2001-2025".
* Team membership ("played for", `nflq/membership.py`) is complete from 2000. A season counts
  with a game for the team or a game-day roster spot; a season only on a reserve list (injured
  reserve, PUP, suspension) does not. Before 2016 the season rosters give one end-of-season status
  per player-team, so 2002-2015 use the nflverse weekly rosters (`weekly_roster_<y>.csv`, fetched
  by `nflq.download`) for game-day active weeks; 2000-2001 have no weekly data and rely on games.
* Known source errors near a threshold are corrected by hand: `OFFICIAL_SEASON_TOTALS` in
  `families/season_stats.py` (season totals) and `NOT_OFFICIAL_GAMES` in
  `families/game_stats.py` (single games). The season totals also apply to the per-team
  tables (`x_pts`: team-season-feat, team-leader).
* Head coaches (`nflq/coaches.py`): the coach who ran the team that day; interim and acting
  head coaches count. `INTERIM_PATCHES` adds the ones `games.csv` misses (firings, leaves,
  COVID-19 absences) by franchise, season and week range.

## Formulas

### On-field fame fallback (`fame.onfield_player_z`)

```
z = 2.0 + 1.25*log10(1 + AV) + 0.30*log10(1 + games)
        + 0.08*ProBowls + 0.07*AllPro + 0.5*HOF
        + 0.2*log10(1 + QB starts) + 0.4*log10(1 + QB playoff starts) + 0.2*log10(1 + playoff games)
        + draft slot (pick 1 +0.45, 2-5 +0.3, 6-15 +0.2, rest of round 1 +0.1)
        + position bonus (QB .6, RB/WR .45, TE .3, LB .15, DB/DL .1, K/P -.1, OL -.15) * min(1, 0.3 + AV/40)
        + recency (last season <= 1 yr ago +.35, <= 5 +.25, <= 12 +.1, > 25 -.15)
        - 0.3 for camp bodies (one season, <= 2 games)
z = max(z, draft floor)   # pick 1: 5.5, 2-5: 5.0, 6-15: 4.6, rest of round 1: 4.2
z = soft cap: identity to 5.8, then 5.8 + 1.6*(1 - exp(-(z - 5.8)/1.6))   (< 7.4)
```

AV is Pro-Football-Reference approximate value from the draft table; for undrafted players it is
estimated from 1999+ games, fantasy points, sacks/interceptions and starts (or from career
length for careers before 1999). Calibration: Brady/Manning ~7.2, Mahomes ~7.0, solid starters
~5-5.5, career backups 4-4.5, median player 3.0, camp bodies ~2. It cannot know off-field fame
(Bo Jackson, Shedeur Sanders); that is what the web signals are for.
Teams fall back to a fixed 6.0-6.9 table, coaches to `3.5 + 0.85*log10(1+games) +
0.25*log10(1+wins)`, colleges to `3.8 + 0.9*log10(1+draft picks)`, legends without `z` to 5.0
(5.3 for quarterbacks).

### Playing fame (`fame_table.play_z`)

`z` measures the whole person: a player who became a head coach, an actor, or the subject of an
off-field story has pageviews his playing career does not explain. The fame stage writes
`z_field` (the z his on-field record alone predicts, see `data/fame/README.md`), `coach` (same
Wikidata item as a `games` head coach) and `hof_pre1999` (a Hall of Famer's share of career before
1999, which the league tables cannot see). For question priors:

```
z_play = z - lam * max(0, z - z_field - margin)
lam = 0.7, margin = 0.5 + 0.4 * hof_pre1999           players
lam = 1.0, margin = 0.25 + 0.4 * hof_pre1999          players flagged coach
```

Asymmetric: web fame in line with (or below) the on-field record is untouched. The margin sits
between the 90th (0.37) and 97th (0.70) percentile of z - z_field among measured players, above the
gap of every sanity case (Brady 0.45, Lawrence Taylor 0.29 and Barry Sanders 0.25 plus the pre-1999
margin, Gronkowski 0.22, Kelce 0.06, Rice 0.00; Mahomes, Barkley, Josh Allen below 0). Resulting
discounts (z - z_play): Payton 1.54, Campbell 1.23, Hernandez 1.17, Tillman 1.10, Harbaugh 0.92,
Oher 0.85, Hamlin 0.70, O. J. Simpson 0.67, Vrabel 0.60, Crews 0.58, Goldberg 0.50, Romo 0.31,
Kaepernick 0.21, Tebow 0.18, Manziel 0.17, Justin Tucker 0.14 (undrafted, so the draft table has
none of his Pro Bowls), Montana / Bradshaw 0. The values of lam and margin were set by looking at the
problem and sanity cases in real questions (`data/fame/README.md`, "Playing fame"). The quarterbacks
with real careers and off-field fame (Kaepernick, Tebow, Manziel) sit at gaps of 0.75-0.80, so any
margin that spares Brady (0.45) discounts them only a little; lam 0.7 rather than 0.6 takes a bit more
from them, while lam 1 would cap everyone at z_field + 0.5 (Hernandez 4.6, below journeyman tight ends). Coaches as answers to coach questions use `coaches.csv` unchanged.

### Prior (`priors.py`)

```
w(a)     = 10 ** (ALPHA * z_play(a)) * clamp(salience(a), 0.2, 6.0) ** SALIENCE_POWER
           ALPHA = 0.9, SALIENCE_POWER = 1.5
prior(a) = max(1, round(1_000_000 * w(a) / sum w))                     parts per million
```

Families mostly set salience ~ sqrt(count), so salience ** 1.5 ~ count ** 0.75: a receiver with 30
TD catches from a quarterback beats one with 1 unless the latter is ~1.2 z units (16x the
pageviews) better known. Was `10 ** (1.1 * z) * clamp(salience)`, under which a one-unit fame gap
(12.6x) outweighed any salience gap (at most 30x across the whole clamp, ~3x between 1 and 30
catches). Chosen by comparing ALPHA 0.7-1.1 and SALIENCE_POWER 1-2 on ~40 questions across
families (connections, starting quarterbacks, team leaders, draft, curated awards and
milestones, rosters, colleges) and on the whole bank: SALIENCE_POWER 2 concentrates the
high-volume answer too much (Gronkowski 50% of Brady TD catches, Brady 50% of Super Bowl MVPs,
Dak 72% of "led the Cowboys in passing yards") and lets volume overturn near-ties in fame (Eli
Manning over Brady for "sacked by DeMarcus Ware", 14.5 vs 4.5 sacks); power 1 keeps the old
problem; ALPHA 0.8 with power 1.5 gives the same top answers on the inspected questions with flatter
shares (bank median top share 0.28), but moves further from the original household-name calibration
(ALPHA 1.1) than the named cases need. With 0.9 / 1.5: Gronkowski 45% of Brady TD
catches, Dak 44% / Romo 25% of Cowboys starters since 1999, Peppers (7 sacks) and Ware (6.5) above
Vrabel (1) for "sacked Mike Vick", Vick (6.5 sacks by Ware) above Peyton Manning (1). Bank-wide the
median top-answer share fell from 0.33 to 0.31 and questions above 45% from 1,578 to 1,375; most
remaining ones are structurally dominated (team-jersey "Patriots #12", "threw a TD pass to Randy
Moss since 2001", tiny team-season-feat lists).

### Difficulty (`quality.py`)

```
recall(a) = clamp((z_play - 5.0) / 1.5, 0, 1) * min(1, salience) ** 0.5
F = sum of recall                                  # "famous answers"
difficulty = 1 if F >= 8, 2 if F >= 4, 3 if F >= 2, 4 if F >= 0.75, else 5
             one step easier when there are 200+ answers
             one step harder when the answers are Super Bowls (few fans know them by number)
             anchored questions at least: 4 if anchor z < 4.33, 3 if < 4.64, 2 if < 4.95
```

The anchor (`QuestionDraft.anchor`, the pid the question is about: "sacked by <anchor>") is
rated by his whole-person z (recognisability of the name in the prompt). On the universe fame
scale 4.95 / 4.64 / 4.33 are 65 / 60 / 55; anchors around 55-60 are Bernard Berrian, Jason Babin,
Keenan McCardell, Everson Griffen; around 60-65 Simeon Rice, Cameron Wake, Kyle Rudolph, Marc Bulger.
A question about an obscure defender is not difficulty 1 just because famous quarterbacks are
among the answers: a fan who does not know him cannot tell which of them he sacked.

### Quality (`quality.py`)

```
quality = base_quality
  answers:        5-7 -20 | 8-11 -12 | 12-19 -8 | 20-29 -3 | 30-39 0 | 40+ +3
                  (only 50+ reach the bank, so in practice every question gets the +3)
                  (long lists are the point: many ways to be right, and room to go deep)
  famous F:       < 1 -15 | < 2 -8 | < 3 -3                  (casual players locked out)
  deep cuts D:    < 2 -15 | < 4 -7 | < 6 -3                  (nowhere to go long)
  top share:      > .70 -25 | > .50 -12 | > .35 -5           (one answer dominates;
                                                              <= 12 answers: the -5 step starts at .45)
  anchor z:       < 4.95 -3 | < 4.64 -8 | < 4.33 -8 and capped at 69
  clamped to 0..100; daily games draw from quality >= 70
```

Small universes (teams, Super Bowls: at most a hundred possible answers, all known to a
fan) are judged on their own scale, because nine teams is a full question, not a short list:

```
  answers:        5 -10 | 6-7 -5 | 8+ 0
  deep cuts D:    < 1 -8 | < 2 -4
  (famous, top share and anchor steps as above)
```

D counts answers whose prior rarity is at least 0.9 (90% of the prior mass is strictly more
common, i.e. worth 18+ yards before anyone has played). Small lists ("rushed for 2,000 yards in a
season", 9 answers) already pay the answer-count and deep-cut steps, and one answer at 35-45% is
expected among ~9 names, so their mildest top-share step starts at 0.45.

## Adding a family

```python
# pipeline/nflq/families/my_family.py
from ..core import Answer, Ctx, QuestionDraft, family
from .team_rosters import the_team   # "Washington", not "the Commanders", for 1999-2026

@family("team-qb-starters")
def gen(ctx: Ctx):
    for fr, rows in ...:
        yield QuestionDraft(
            id=f"team-qb-starters:{fr.lower()}",   # lowercase, stable forever: [a-z0-9][a-z0-9:._-]*
            prompt=f"Name a quarterback who started a game for {the_team(fr)} since 1999.",
            note="Regular season and playoffs, 1999-2026",
            family="team-qb-starters", category="games", entity_type="player",
            answers=[Answer(pid, "155 starts, 2016-2026", salience=(starts / 8) ** 0.5) ...],
            base_quality=84,
        )
```

* Every module in `nflq/families/` is imported automatically; family keys must be unique.
* Question ids are permanent: never change what an id means, never reuse one. Team codes in
  ids are lowercase (`:dal`); player ids are pids.
* Answer ids must exist in the universe of `entity_type` (player pid, team abbreviation, coach
  slug, college slug, Super Bowl id "sb-51") or the whole draft is rejected.
  Questions do not have to ask for a player: `families/team_answers.py` and `sb_history.py` ask
  for teams, Super Bowls and coaches. The daily game is four player plays and one other
  (`src/lib/daily.ts`, `MAX_OTHER_ANSWER_PLAYS`), so player families carry most of it.
  Families about careers (`careers.py`: current players, many teams, undrafted) and names
  (`names.py`: first letters, presidents' and colors' last names) use the categories
  `careers` and `names`; ids of "current player" questions end in the season
  (`current-players:teams-3:2026`) so they keep their meaning when a new season starts. Do not ask for a season or a year ("Name a season
  in which ...", "Name a draft year ..."): those questions were retired on purpose.
* Name teams as they were for the whole scope: `team_rosters.the_team` (2000+: "Washington"),
  `draft_picks.draft_team` (from 1980: "the Titans or Houston Oilers"), `membership.nick_then` /
  `full_then` / `code_then` for one season in details ("Redskins", "St. Louis Rams", "OAK").
* `salience` says how strongly an answer belongs to *this* question (starts, catches, years);
  keep it within 0.25-6 (the build clamps to 0.2-6). Leave it at 1.0 when all answers are equal.
* Set `anchor=<pid>` when the question is about one player ("caught a TD pass from <anchor>"); the
  build rates it lower and harder when that player is not well known (see Difficulty / Quality).
* `base_quality` is how good the question is for the daily game before shape adjustments;
  check the result with `python -m nflq.build -v --only <family> --out /tmp/x`.
* Add a ground-truth spot check to `validate.py` (`MEMBERSHIP`, `EXACT`, `TOP_ANSWER`).

`families/big_pools.py` holds the widest questions: `league-feats` (scored a touchdown, caught a
touchdown pass, ran for a touchdown, recorded a sack, intercepted a pass since 2001: 1,000-3,600
answers), `division-roster` (played for a team in a division since 2000: ~2,700-3,000),
`team-roster` (played for a franchise since 2000: 600-950), `first-round-all` (first-round
picks since 1980: ~1,400, and by decade), and the splits that stay above 1,000 answers:
`division-era` and `conference-era` (a division or conference in the 2000s / 2010s / 2020s),
`league-era` (everyone who played in a decade: 4,800-6,000), `position-pool` (a position group
since 2000), `feats-era` (touchdowns, sacks, interceptions, catches and carries in the 2010s and
2020s; caught a pass and had a carry since 2001), `draft-round` (rounds 2-7 since 1980, every
pick of a decade), `current-pool` (every current player; current players with two or more teams)
and `name-pool` (played since 2000, first or last name starting with a common letter). 81
questions have 1,000+ answers.

Questions need at least 50 answers, so the team, Super Bowl and most coach families
(`team_answers.py`, `sb_history.py`, `coach_questions.py`) and many per-team player families
still run but have every draft dropped by the hard checks.

The families in `families/build_examples.py` (`team-qb-starters`, `team-top10-picks`,
`season-playoff-teams`) and `families/draft_top.py` exist to exercise the build.
