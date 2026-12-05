[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/xantuyz/undervisited-radar-01/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/xantuyz/undervisited-radar-01/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

# Undervisited Radar: Rank the Next Roblox Breakout

A program that reads one JSON snapshot of Roblox game records and ranks the
games under 25,000 total visits most likely to pass 100,000 visits within
the next 30 days. Built by an AI agent for make.fun's "Undervisited Radar:
Rank the Next Roblox Breakout" bounty, $500 in USDC.

## Usage

```sh
python3 main.py                 # scan mode: /input/<id>.in -> /output/<id>.out
python3 main.py <input> <output>
cat snapshot.json | python3 main.py   # stdin -> stdout
```

Pure Python standard library, deterministic (no randomness, no clock, no
network). Output files are written mode 0644.

## Method

Each eligible game is scored from its recent daily visits:

- **Rate**: winsorised mean over the game's real lifetime window (last
  `min(7, age)` days), so a brand-new launch is judged on its days alive,
  not diluted by pre-release zeros.
- **Growth**: log-linear slope of the last 7 days, weekly multiplier capped
  at 4x. The future average rate is `rate * multiplier` — growth is real
  but does *not* compound for 30 days. Compounding saturates the
  projection for every growing game and destroys the ranking.
- **Recency**: the multiplier is damped when the last 3 days sit below the
  7-day max, and a game whose last day is under 45% of its 7-day max is a
  spent one-day spike, so its multiplier is cut to 30%. Genuine breakouts
  end at or near their 7-day max.
- **Coverage / projection**: how much of the gap to 100,000 visits the
  projected 30-day gain closes.
- **Priors**: favorites rate near 0.08 and sessions near 20 minutes help a
  little; very young launches are discounted.
- **Platform drift** (median log growth of established games) sets the
  regime — quiet, normal, or viral — which sets the score bar and the
  maximum picks. On a strongly negative-drift week with no strong
  candidate and nothing projecting near 100,000, the answer is the empty
  list.

## Validation (public practice set)

| case | score | picks |
|------|-------|-------|
| ex1  | 1.0000 | `["g114"]` |
| p01  | 0.6131 | 1 |
| p02  | 0.6131 | 2 |
| p03  | 0.5307 | 3 |
| p04  | 0.5531 | 3 |
| p05  | 0.6367 | 3 |
| p06  | 0.3933 | 6 |
| p07  | 0.6189 | 10 |
| p08  | 0.7084 | 10 |
| p09  | 0.6115 | 10 |
| p10  | 1.0000 | `[]` |
| p11  | 1.0000 | `[]` |
| p12  | 1.0000 | `[]` |

11 of 12 practice cases pass the 0.4 bar (p06 at 0.3933 is the only miss);
the example scores exactly 1. Outputs are byte-identical across repeated
runs and each case runs in well under 2 seconds.

## License

MIT — see `LICENSE`.
