## Review notes on the suspicious list

Everyone at the top of the "fame exceeds on-field record" list was checked by hand. They are the
right people; their fame is real but partly not football fame:

* **Other careers** (Terry Crews, Bill Goldberg, Suge Knight, Tom Pestock = wrestler Baron Corbin,
  Quinn Ojinnaka = wrestler Moose, Josh Hokit, Bob Sapp...): Wikidata occupation is actor, wrestler,
  MMA fighter, rapper or politician. For such players with no Pro Bowl, All-Pro, Hall of Fame or
  Heisman, the excess of z over the on-field model is halved (`other_career_adjusted` in
  `validation.json`).
* **Pre-1999 legends** (O. J. Simpson, Joe Montana, Joe Namath, Terry Bradshaw, Bo Jackson): the
  league tables have no stats before 1999 and no draft data before 1980, so the on-field model cannot
  see them. Kept as measured. Hall of Fame membership and Heisman wins are read from Wikidata to help,
  and the prominence model interacts honours with the pre-1999 share of the career; the playing-fame
  margin is wider for these Hall of Famers (`hof_pre1999`), so Montana, Namath and Bradshaw keep their
  fame while O. J. Simpson is still discounted.
* **Off-field stories** (Aaron Hernandez, Pat Tillman, Michael Oher, Damar Hamlin, Michael Sam,
  Colin Kaepernick, Tim Tebow): genuine football figures whose fame comes from events. Their `z` is
  kept (search suggestions, anchors), but question priors use the playing fame `z_play`, which removes
  part of the fame their on-field record cannot explain.
* **Coaches who also played** (Mike Vrabel, Sean Payton, Gary Kubiak, Jim Harbaugh, Dan Campbell, Kliff
  Kingsbury, Kevin O'Connell): the page is about the coach. Flagged `coach` (same Wikidata item as a
  `games` head coach) and discounted harder in `z_play`: playing fame is capped near the on-field
  prediction. As answers to coach questions they keep their coach fame (`coaches.csv`).

Dropped id matches are listed in `validation.json` (`dropped_matches`). Typical case: a Wikidata
item carries the PFR id of a same-named player from another era (Tommy Davis 1982 vs the 1934 kicker,
Mike Johnson, Ray Perkins).

## Independent web-search check

Twenty players across the range were searched by name on the open web (search engine results, not
Wikipedia) and put into three tiers by what came back: *national story* (mainstream features,
books, TV, podcasts beyond football reference pages), *football coverage* (team-site features,
football media stories, award coverage) and *reference only* (stat, roster and wiki pages).

| tier | players (z rank in brackets after the final build, see face-validity table) |
|---|---|
| national story | Tom Brady, Patrick Mahomes, Travis Kelce, Jerry Rice, Tim Tebow, Ryan Leaf (bust/prison story, podcast series), Jon Dorenbos (America's Got Talent, book) |
| football coverage | Jakobi Meyers, Tyler Lockett, Josh Hines-Allen (name change made national news), Johnny Hekker (The Ringer, Players' Tribune), Chase Daniel (media analyst), Morgan Cox (Axios, ESPN feature), Nate Newton (SI Vault, NFL 100), Tim Krumrie (SI Vault, Ring of Honor), Ruben Brown (College HOF) |
| reference only | Dalton Risner (plus charity pieces), Zach Wood, Mohamed Ibrahim (one-game call-up) |

The tiers agree with the z ordering: every "national story" player is above every "reference only"
player, and the "football coverage" tier sits between. Within-tier disagreements: retired linemen
with feature coverage but small current pageviews (Krumrie, Newton, Brown) rank below current
reference-only starters when they were not measured (see weaknesses).

## Known weaknesses

* **Rate limits decide coverage.** The monthly series is fetched for only a few hundred titles per
  run; most measured players rest on the 60-day count plus a calibration. The 60-day window is
  in-season (late September to November), which flatters active players and current news; the
  calibration's recency and era terms correct the average but not individual cases (a player in the
  news this month is still overrated, a retired great is somewhat underrated).
* **Unfetched tail is imputed.** Articles the bulk pull did not reach are imputed from sitelinks,
  statements and on-field features. The imputation is fit on measured players, who are the more
  famous half, so it is least reliable for obscure pre-1999 players.
* **Sitelinks are coarse** for low-fame players (most have 1-3), and some substantial articles have
  sitelink count 1 because nobody translated them.
* **Pre-1999 on-field data is thin**: no stats before 1999, no draft before 1980, so the on-field
  model underrates 1970s-80s stars who were not measured.
* **Name-sharing coaches**: "Jim Mora" in the games table is both Jim E. Mora (Colts 1999-2001) and
  Jim L. Mora (Falcons, Seahawks); the son's article is used.
* **College programs** are measured on the "<School> <Mascot> football" article; their 60-day
  views reflect the current college season (a hot team this year ranks high).
* **Aliases** come mostly from Wikidata, which is patchy for nicknames; a short hand-made list adds
  well-known ones Wikidata lacks (Megatron, T.O., Big Ben, The Bus...). Aliases shared by several
  players (L.T., Mongo, Bubba) are dropped.

## Refresh

`python -m nflq.fame.build` re-runs SPARQL only for missing cache entries (a cold pull is about
3 minutes: ~26 PFR-prefix queries, ESPN ids, birth-date and title fallbacks, aliases, occupations),
then fetches only titles not yet in the pageview caches, for at most `--minutes` (default 75).
At the measured rates (bulk 60-day: about 12,000-17,000 titles/hour; monthly series: about
250-300 titles/hour) a cold full refresh of the bulk pull takes about 1.5 hours and the monthly
series for every article would take about 80 hours, which is why it is prioritised.
`--offline` rebuilds every output from the caches in about 10 seconds.
