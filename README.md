# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/xantuyz/undervisited-radar-01/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/xantuyz/undervisited-radar-01/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A small offline program that reads a snapshot of Roblox games and ranks the
undervisited ones (under 25,000 visits) most likely to break out past
100,000 visits within the next 30 days. Built for make.fun's
"Undervisited Radar: Rank the Next Roblox Breakout" bounty.

## How to run

```sh
# Harness mode: reads /input/<id>.in, writes /output/<id>.out
python3 main.py

# Explicit files:
python3 main.py snapshot.json answer.json

# Or pipe a snapshot through stdin/stdout:
python3 main.py < snapshot.json
```

Input is one JSON object: `{"snapshot_date": "YYYY-MM-DD", "games": [...]}`,
each game carrying `id`, `visits`, `favorites`, `avg_session_min`,
`days_since_release` and 14 daily visit counts (oldest first). Output is
`{"ranked": [...]}` with at most 10 eligible game ids, or an empty list when
nothing looks like a breakout. Python 3.13, standard library only, no
network, no randomness — the same input always produces the same bytes.

## Approach

For each eligible game the program works on the game's *active* history —
daily visits with pre-release leading zeros stripped, so a 4-day-old launch
is judged on its 4 real days — and on a *clean* series where each day is
capped at twice the last-7 median, so one viral day cannot fake a trend.
It combines the sustained daily rate (clean last-7 mean) against the rate
the game still needs, the log-linear growth slope, recent momentum
(last-3 vs previous-3 days), the week-over-week ratio, and small priors
for favorite rate (best near 0.08) and session length (best near 20 min).

Two filters keep the list honest. A *plausibility* factor compares the
daily growth the game would need to reach the required rate by day 15
with the slope it actually shows — a tiny game growing fast in relative
terms but still 100x short in absolute terms is discounted hard. And two
hard gates skip games outright: one whose last 3 days fell below 70% of
the previous 3, and an established game whose last week fell below 80%
of the previous week — neither ever broke out in the practice data.
Single-day spikes are penalised, and slopes estimated from only a couple
of days of history are discounted.

Platform drift — the median week-over-week log growth of established
games — classifies the week as quiet (drift below 0), normal, or viral
(above 0.08) and sets the pick threshold (0.60 / 0.50 / 0.45) and the
pick cap (3 / 6 / 10). When drift falls below −0.09 the whole platform
is shrinking and the program answers with an empty list, which is the
only correct answer for a week where nothing breaks out. It never pads
the list: fewer strong picks beat extra weak ones, because every wrong
pick dilutes the score.
