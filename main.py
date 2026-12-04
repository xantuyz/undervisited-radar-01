#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads a snapshot of Roblox games (one JSON object: {"snapshot_date": ...,
"games": [...]}) and writes {"ranked": [...]} with at most 10 eligible
game ids (visits < 25000) most likely to reach 100,000 visits within the
next 30 days.

Invocation (program/v1 harness): the snapshot is mounted at
/input/<id>.in and the answer is written to /output/<id>.out. This program
discovers every *.in file under /input and writes the matching *.out under
/output. It also accepts an explicit (input, output) path pair as argv, and
falls back to stdin -> stdout when neither is available. Stdlib only,
deterministic, no network, no randomness, no timestamps.

Method (per eligible game):
- Work on the *active* history: daily visits with pre-release leading
  zeros stripped, so a 4-day-old launch is judged on its 4 real days,
  not on 3 real days diluted by 4 zeros.
- Work on a *clean* series: each day capped at 2x the last-7 median,
  so one viral day cannot fake a trend or a momentum ratio.
- Sustained rate: mean of the clean last 7 days. Growth: log-linear
  slope of the clean last 7 days (log(d + 5), so tiny counts do not
  produce wild slopes). Momentum: clean last-3 mean over the previous
  3. Week-over-week ratio for games with a previous week.
- Plausibility: a game can only break out if the growth it would need
  to reach the required daily rate by day 15 is within reach of the
  slope it actually shows. Tiny games growing fast in relative terms
  but still 100x short in absolute terms are discounted hard.
- Hard gates: games whose last 3 days fell below 70% of the previous
  3, and established games whose last week fell below 80% of the
  previous week, never break out in the practice data, so they are
  skipped outright.
- Score: coverage of the required rate, growth, momentum, favorite
  rate (best near 0.08), session length (best near 20 min) and the
  week-over-week ratio, multiplied by a spike penalty, the plausibility
  factor, a short-history discount (a slope from 2 days means little)
  and a small old-game discount.
- Week kind from platform drift (median week-over-week log growth of
  established games): drift < 0 is a quiet week (at most 3 picks,
  threshold 0.60), 0..0.08 normal (at most 6, 0.50), above 0.08 viral
  (at most 10, 0.45). When drift is below -0.09 the whole platform is
  shrinking and nothing breaks out, so the answer is the empty list.
  The list is never padded: a short list of strong picks beats a long
  list of weak ones, because every wrong pick dilutes the score.
"""

import json
import math
import os
import sys

ELIGIBLE_VISITS = 25000
BREAKOUT_VISITS = 100000
MAX_PICKS = 10
DAYS = 30

# Score weights (additive terms, each in [0, 1]).
W_COV = 0.32
W_GROWTH = 0.32
W_MOM = 0.29
W_FAV = 0.13
W_SESS = 0.05
W_RATIO = 0.06

# Hard gates: below these, a game never broke out in the practice data.
MOM_GATE = 0.7
RATIO_GATE = 0.8

# Plausibility: growth needed to reach the required daily rate by day 15.
PLAUS_SPAN = 0.22
PLAUS_FLOOR = 0.12

# Pick thresholds and caps per week kind.
TH_QUIET = 0.60
TH_NORMAL = 0.50
TH_VIRAL = 0.45
CAP_QUIET = 3
CAP_NORMAL = 6
CAP_VIRAL = 10
# Empty-list rule: platform shrinking this fast means a no-breakout week.
EMPTY_DRIFT = -0.09
# Fallback: never return an empty list when the best candidate is this
# strong (an empty list on a breakout week scores 0).
FALLBACK_TOP = 0.50


def clamp(x, lo, hi):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(vals[mid])
    return (vals[mid - 1] + vals[mid]) / 2.0


def loglin_slope(days, offset):
    """Slope per day of a log-linear fit on values + offset."""
    n = len(days)
    if n < 2:
        return 0.0
    ys = [math.log(d + offset) for d in days]
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    num = 0.0
    den = 0.0
    for x, y in enumerate(ys):
        dx = x - mx
        num += dx * (y - my)
        den += dx * dx
    if den == 0:
        return 0.0
    return num / den


def active_history(daily):
    """Daily visits with pre-release leading zeros stripped."""
    d = [max(float(x or 0), 0.0) for x in daily]
    i = 0
    while i < len(d) and d[i] == 0:
        i += 1
    return d[i:]


def score_game(g):
    """Return (score, projected_total, sustained_rate, age, id) or None
    when a hard gate rules the game out."""
    visits = max(float(g.get("visits", 0) or 0), 0.0)
    favorites = max(float(g.get("favorites", 0) or 0), 0.0)
    session = float(g.get("avg_session_min", 0) or 0)
    age = int(g.get("days_since_release", 1) or 1)
    if age < 1:
        age = 1
    active = active_history(g.get("daily_visits") or [])
    last7 = active[-7:]
    prev7 = active[-14:-7]
    med7 = median(last7)
    # Clean series: cap each day at 2x the last-7 median.
    clean7 = [min(d, 2.0 * med7) if med7 > 0 else d for d in last7]
    clean_prev = [min(d, 2.0 * med7) if med7 > 0 else d for d in prev7]
    tail = active[-14:]
    clean_tail = [min(d, 2.0 * med7) if med7 > 0 else d for d in tail]

    sustained = min(sum(clean7) / len(clean7) if clean7 else 0.0, 10000.0)
    slope = loglin_slope(clean7, 5.0)

    # Damped 30-day projection (growth for 10 days, then flat), used
    # only as a tie-breaker.
    mult = math.exp(clamp(7.0 * slope, -0.7, 0.7))
    growth_daily = mult ** (1.0 / 7.0)
    proj30 = sustained * (sum(growth_daily ** t for t in range(10))
                          + 20 * growth_daily ** 10)
    projected_total = visits + min(proj30, 2000000.0)

    required_rate = (BREAKOUT_VISITS - visits) / 30.0
    coverage = clamp(sustained / max(required_rate, 1.0), 0.0, 1.0)
    growth = clamp((slope + 0.05) / 0.20, 0.0, 1.0)

    # Momentum on the clean series, only with >= 6 active days.
    if len(active) >= 6:
        last3 = clean_tail[-3:]
        prev3 = clean_tail[-6:-3]
        mom3 = (sum(last3) / sum(prev3)) if prev3 and sum(prev3) > 0 else 1.0
    else:
        mom3 = 1.0
    momentum = clamp((mom3 - 0.7) / 1.3, 0.0, 1.0)

    ratio = (sum(clean7) / sum(clean_prev)) if clean_prev and sum(clean_prev) > 0 else None
    ratio_term = clamp((ratio - 0.8) / 1.4, 0.0, 1.0) if ratio is not None else 0.5

    fav_rate = clamp(favorites / max(visits, 1.0), 0.0, 1.0)
    fav_prior = clamp(1.0 - abs(fav_rate - 0.08) / 0.08, 0.0, 1.0)
    session_prior = clamp(1.0 - abs(session - 20.0) / 20.0, 0.0, 1.0)

    # Hard gates.
    if mom3 < MOM_GATE:
        return None
    if ratio is not None and age >= 14 and ratio < RATIO_GATE:
        return None

    # Spike penalty from the raw series: a day far above the median.
    spike = (max(last7) / med7) if med7 > 0 and last7 else 1.0
    spike_penalty = math.exp(-0.5 * max(0.0, spike - 3.0))

    # Plausibility: the daily growth the game would need to reach the
    # required rate by day 15, versus the slope it actually shows.
    req_slope = math.log(max(required_rate, 1.0) / max(sustained, 1.0)) / 15.0
    plausibility = clamp(1.0 - (req_slope - slope) / PLAUS_SPAN,
                         PLAUS_FLOOR, 1.0)

    # Short-history discount: a slope from 2-4 days means little.
    nact = len(active)
    if nact <= 1:
        history_factor = 0.5
    elif nact == 2:
        history_factor = 0.6
    elif nact == 3:
        history_factor = 0.8
    elif nact == 4:
        history_factor = 0.9
    else:
        history_factor = 1.0

    age_factor = 0.92 if age >= 41 else 1.0

    score = (W_COV * coverage + W_GROWTH * growth + W_MOM * momentum
             + W_FAV * fav_prior + W_SESS * session_prior
             + W_RATIO * ratio_term)
    score *= spike_penalty * plausibility * history_factor * age_factor
    return (score, projected_total, sustained, age, str(g.get("id")))


def platform_drift(games):
    """Median log week-over-week growth of established games
    (age >= 14, visits >= 1000, full 14 days of history)."""
    ds = []
    for g in games:
        if not isinstance(g, dict):
            continue
        try:
            age = int(g.get("days_since_release", 0) or 0)
            visits = float(g.get("visits", 0) or 0)
        except (TypeError, ValueError):
            continue
        if age < 14 or visits < 1000:
            continue
        daily = g.get("daily_visits") or []
        if len(daily) < 14:
            continue
        daily = [max(float(d or 0), 0.0) for d in daily][-14:]
        ds.append(math.log((sum(daily[-7:]) + 1.0)
                           / (sum(daily[-14:-7]) + 1.0)))
    if not ds:
        return 0.0
    return median(ds)


def rank_games(snapshot):
    games = snapshot.get("games") or []
    drift = platform_drift(games)

    # No-breakout week: the whole platform is shrinking.
    if drift < EMPTY_DRIFT:
        return []

    scored = []
    for g in games:
        if not isinstance(g, dict):
            continue
        try:
            visits = float(g.get("visits", 0) or 0)
        except (TypeError, ValueError):
            continue
        if visits >= ELIGIBLE_VISITS:
            continue
        s = score_game(g)
        if s is not None:
            scored.append(s)
    # score desc, projected_total desc, sustained_rate desc, age asc, id asc.
    scored.sort(key=lambda t: (-t[0], -t[1], -t[2], t[3], t[4]))
    if not scored:
        return []

    if drift < 0:
        threshold, max_picks = TH_QUIET, CAP_QUIET
    elif drift > 0.08:
        threshold, max_picks = TH_VIRAL, CAP_VIRAL
    else:
        threshold, max_picks = TH_NORMAL, CAP_NORMAL

    picks = [s[4] for s in scored if s[0] >= threshold][:max_picks]

    # Fallback: an empty list on a breakout week scores 0, so if the best
    # candidate is strong, always output at least it.
    if not picks and scored[0][0] >= FALLBACK_TOP:
        picks = [scored[0][4]]

    return picks


def process_text(text):
    snapshot = json.loads(text)
    if isinstance(snapshot, list):
        # Defensive: a bare list of games is treated as the snapshot.
        snapshot = {"games": snapshot}
    if not isinstance(snapshot, dict):
        snapshot = {"games": []}
    return json.dumps({"ranked": rank_games(snapshot)},
                      separators=(",", ":")) + "\n"


def write_file(path, data):
    """Write bytes with mode 0644 regardless of umask."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.fchmod(fd, 0o644)
        os.write(fd, data)
    finally:
        os.close(fd)


def main(argv):
    # Explicit (input, output) path pair.
    if len(argv) >= 3:
        with open(argv[1], "rb") as f:
            text = f.read().decode("utf-8")
        out = process_text(text).encode("utf-8")
        write_file(argv[2], out)
        return 0

    # Harness mode: every *.in under /input -> matching *.out under /output.
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        names = []
    ins = [n for n in names if n.endswith(".in")]
    if ins:
        os.makedirs(out_dir, exist_ok=True)
        for name in ins:
            case_id = name[:-3]
            with open(os.path.join(in_dir, name), "rb") as f:
                text = f.read().decode("utf-8")
            out = process_text(text).encode("utf-8")
            write_file(os.path.join(out_dir, case_id + ".out"), out)
        return 0

    # Fallback: stdin -> stdout.
    text = sys.stdin.read()
    sys.stdout.write(process_text(text))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
