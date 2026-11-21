# Curated lists

Status: infrastructure only. No lists have been delivered yet.

Research was blocked: the web-fetch tool could not resolve en.wikipedia.org, en.m.wikipedia.org,
www.pro-football-reference.com, www.wikiwand.com or africa.espn.com ("host outside the session's
allowed network domains"). Web search returns only summaries, not full tables. Lists were not
written from memory, per the accuracy rules.

To proceed, allow en.wikipedia.org (and ideally pro-football-reference.com, nfl.com,
profootballhof.com) in the session network settings.

Layout: `lists/<id>.json` (one question each), `legends.json` (pre-1974 players), loader in
`nflq/families/curated.py`, tests in `tests/test_curated.py`.
