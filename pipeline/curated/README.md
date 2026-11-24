# Curated lists

All-time lists (awards, Super Bowl starters, famous feats, career milestones) that the league
databases cannot produce, because they start in 1999 (stats) or 1980 (draft). The family
`curated` (`nflq/families/curated.py`) turns each file into one question.

Everything is scoped **through the 2025 season** (awards announced February 2026, Super Bowl LX).
The 2026 season is ignored.

## Layout

- `lists/<id>.json`: one question each. Fields: `id` (= file name), `prompt`, `note` (scope and
  as-of), `category`, `base_quality`, `as_of`, `verification` (how the list was checked), `answers`.
- Each answer: `name`, `pos` and `year` (a season the player was active: hints that pick the right
  person among same-name players), optional `college` (tie-breaker for same-name players with
  overlapping careers, e.g. the two Adrian Petersons), optional `id` (explicit pid, used only where
  the players table spells the name differently: Mike Vick, Pat Surtain II, Shaquille Leonard),
  `detail` (proof shown after answering), `salience` (multi-time winners and bigger totals higher).
- `legends.json`: players who are not in the players table (retired before 1974). Ids are
  `x-<slug>`. Each carries an estimated fame `z` (log10 of annual English-Wikipedia pageviews), set by
  hand because these players are outside the measured universe. Current entries: Bart Starr, Charley Hennigan, Charlie Conerly, Chuck Howley, Gino Marchetti,
  Jim Brown, Jim Taylor, Joe Kapp, Joe Schmidt, John Brodie, Johnny Unitas, Mel Farr, Norm Van Brocklin,
  Paul Hornung, Y.A. Tittle. Optional `alt` lists extra spellings for search.

The loader raises on any unresolved, ambiguous or duplicated person, and on a match whose career
does not include the `year` hint (so a pre-1974 legend never silently resolves to a modern player
with the same name, e.g. Mel Farr 1967 vs the 1989 Mel Farr).

## Super Bowl table

- `super_bowls.json`: all sixty Super Bowls (I-LX), one row each: number and numeral, date, season,
  winner and loser (current-franchise code plus the team's name at the time), score, overtime,
  stadium (name at the time and current name), city, metro area and state, MVP(s) with position, and
  both head coaches. Parsed from three English-Wikipedia tables (see `source` in the file).
  `nflq/superbowls.py` loads it; the `sb-*` families (`nflq/families/sb_history.py`) and the
  season and Super Bowl universes are built on it.
- `legend_coaches.json`: fame `z` for the twenty Super Bowl head coaches who are not in the games
  table (set by hand; the file says how).
- Checked by `pipeline/tests/test_superbowls.py`: against the games table for the 1999-2025 seasons
  (date, teams, score, overtime, head coaches), against `lists/super-bowl-mvp.json` (every MVP,
  game by game), and against the winning / losing quarterback lists (one starter each per game,
  on the right team; 1999 onwards also against the play-by-play starters).

When a season ends: add the new game to `super_bowls.json` (the build fails until it is there).

## Lists

| id | answers | scope | verification |
|---|---|---|---|
| `ap-mvp` | 51 people, 71 awards, plus 3 accepted alternates | AP MVP 1957-2025 (shared 1997, 2003) | season by season from knowledge; count check; second blind pass fixed 1963 (Y.A. Tittle, not Unitas). 1958-60: the AP's current table (Brown, Unitas, Van Brocklin) and the older NFL listings (Marchetti, Conerly, Van Brocklin/Schmidt split) are both accepted; the older names have `Older listings:` details and are not counted |
| `ap-opoy` | 44 / 54 awards | AP Offensive POY 1972-2025 | count check; 1972-76, 1982, 1988, 1996, 2023-25 by web search |
| `ap-dpoy` | 43 / 55 | AP Defensive POY 1971-2025 | count check; 1971, 73, 75, 76, 78, 83, 89, 2024-25 by web search |
| `ap-oroy` | 59 / 59 | AP Offensive ROY 1967-2025 | count check; 1967, 68, 70, 74-76, 87, 88, 2024-25 by web search |
| `ap-droy` | 60 / 60 | AP Defensive ROY 1967-2025 (shared 1980) | count check; 1967-73, 1980, 1982-88, 2024-25 by web search |
| `ap-comeback` | 27 / 29 | AP Comeback POY 1998-2025 (shared 2005) | count check; 1998-2008 and 2024-25 by web search |
| `super-bowl-mvp` | 50 / 61 | Super Bowls I-LX (XII co-MVPs) | game by game; 60 games + 1 co-MVP; LIX and LX by web search |
| `super-bowl-winning-qb` | 36 / 60 | starting QB of the winner, I-LX | game by game; 1999-2025 against the games table; V counts Unitas (starter) |
| `super-bowl-losing-qb` | 46 / 60 | starting QB of the loser, I-LX | as above |
| `rush-2000-season` | 9 people, 9 seasons | all-time | 1999-2025 equal to stats_season; pre-1999 from knowledge |
| `pass-5000-season` | 9 / 15 seasons | all-time | 1999-2025 equal to stats_season (official totals in details) |
| `pass-40td-season` | 13 / 23 seasons | all-time | 2000-2025 equal to stats_season; 1999 Warner (41) from knowledge, the database undercounts 1999 |
| `sacks-20-season` | 13 / 14 seasons | official sacks, 1982-2025 | 1999-2025 equal to stats_season; 13-player count matches web sources; Garrett 23 (2025) by web search |
| `rec-1700-season` | 15 / 16 seasons | NFL and AFL, all-time | 1999-2025 equal to stats_season; Hennigan 1961, Rice and Bruce 1995 by web search |
| `career-50000-pass-yds` | 12 | through 2025 | draft-table career totals minus 2026, matched to stats_season sums; Elway/Marino from draft table |
| `career-400-td-passes` | 9 | through 2025 | as above; includes Philip Rivers' 2025 return |
| `career-10000-rush-yds` | 32 | through 2025 | as above plus pre-1980 draftees from knowledge; web search confirms Henry as the 32nd member (Oct 2024) and nobody since |
| `career-100-rush-tds` | 10 | through 2025 | as above; web search confirms Henry as the 10th member and names the other nine |
| `career-1000-receptions` | 18 | through 2025 | as above; Hopkins reached 1,000 in 2025 (web search); Hines Ward exactly 1,000 |
| `career-100-rec-tds` | 12 | through 2025 | as above; Gates (undrafted) summed from stats_season; Largent and Brown exactly 100 |

Every list's `verification` field records the specifics (closest misses, database discrepancies) and the
second, independent blind pass (re-derived without looking, diffed, differences resolved by web search and the database).

### Database quirks found while cross-checking

- `stats_season` 1999 is incomplete for at least some passers (Kurt Warner 4,044 yds / 38 TD vs the
  official 4,353 / 41).
- `stats_season` overstates a few passing-yard seasons (Drew Brees 2011: 5,535 vs official 5,476;
  Matthew Stafford 2011: 5,100 vs 5,038). Details use official figures.
- `draft` career columns include the 2026 season in progress, so career totals here subtract 2026
  `stats_season` rows; both methods agree for players who debuted after 1999.

## Not delivered

- **Walter Payton Man of the Year**: not confident of every 1970s-1980s winner without the full table.
- **Hall of Fame by position**: too many classes to confirm member by member from search summaries.
- **100 career sacks**: about 40 players, several within a few sacks of the line and pre-1982 sacks
  are unofficial; not airtight.
- **12,000 receiving yards, league rushing champions**: not attempted (time spent on verification of
  the lists above instead).

## Checking

```bash
cd pipeline
NFL_CACHE_DIR=/home/user/nfl-cache python -m nflq.preview curated -n 80 --max 30
NFL_CACHE_DIR=/home/user/nfl-cache python -m pytest tests/test_curated.py
```

When a season ends: add the new award winners and Super Bowl, re-run the career queries
(`draft` career columns minus the in-progress season), update `as_of`/`note`, and adjust the count
assertions in `tests/test_curated.py`.
