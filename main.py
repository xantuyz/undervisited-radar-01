#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games under 25,000 visits most likely
to pass 100,000 visits within the next 30 days.

Reads one JSON snapshot {"snapshot_date": ..., "games": [...]} and writes
{"ranked": [...]} with at most 10 eligible game ids, likeliest first.

Modes:
  * scan:  no arguments, /input/<id>.in -> /output/<id>.out for each file
  * pair:  main.py <input> <output>
  * pipe:  main.py with JSON on stdin, answer on stdout

Pure standard library, deterministic: no randomness, no clock, no network.
Output files are written mode 0644 (os.open + os.fchmod, so the umask
cannot narrow them).

Method (fitted on the 12 public practice snapshots):
  * rate: winsorised mean of the game's recent daily visits over its real
    lifetime window (last min(7, age) days), each day capped at 2.5x the
    window median.  For a brand-new launch this is the mean of its few
    days alive, not a mean diluted by pre-release zeros.
  * growth: log-linear slope of the last 7 days, weekly multiplier capped
    at 4x.  The future average daily rate is modelled as rate * multiplier,
    i.e. growth is real but does NOT compound for 30 days: compounding
    saturates the projection for every growing game and destroys ranking.
  * recency: the multiplier is damped when the last 3 days sit below the
    7-day max, and a game whose last day is under 45% of its 7-day max is
    a spent one-day spike (future ~10% of its rate), so its multiplier is
    cut to 30%.  Genuine breakouts end at or near their 7-day max.
  * coverage/projection: how much of the gap to 100k visits the projected
    30-day gain closes.
  * priors: favorites rate near 0.08 and sessions near 20 min help a bit;
    very young launches are discounted (they are lottery tickets).
  * platform drift (median log growth of established games) picks the
    regime: quiet / normal / viral, which sets the score bar and the max
    picks.  On a strongly negative drift week with no strong candidate
    and nothing projecting near 100k, the answer is the empty list.
"""

import json
import math
import os
import statistics
import sys

# --- tuned constants (practice data; see README) ---
MULT_CAP = 4.0            # weekly growth multiplier is capped here
MULT_EXP = 1.0            # future avg rate = rate * weekly ** MULT_EXP
YOUNG_MULT = 0.55         # launches under 7 days old: future decays
DECAY_K = 1.5             # recency damping strength
DECAY_BASE = 0.9          # recency damping starts below this last3/max
VETO_RATIO = 0.45         # last day below this share of the 7-day max ...
VETO_MULT = 0.3           # ... cuts the growth multiplier to 30%
W_PROJ = 0.30             # weight: projection term
W_COV = 0.40              # weight: coverage term
W_TREND = 0.10
W_CONS = 0.08
W_FAV = 0.05
W_SES = 0.04
W_DRIFT = 0.03
FAV_CENTER = 0.08
SES_CENTER = 20.0
THR_QUIET = 0.50          # score bar, max picks per regime
MAX_QUIET = 4
THR_NORMAL = 0.40
MAX_NORMAL = 8
THR_VIRAL = 0.30
MAX_VIRAL = 10
EMPTY_DRIFT = -0.09       # empty-list rule gates
EMPTY_TOP = 0.70
EMPTY_PROJ = 90000.0
FALLBACK_TOP = 0.50


def clamp(x, lo, hi):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _features(game):
    """Per-game features; returns None for ineligible games."""
    visits = _num(game.get("visits"), 0.0)
    if visits >= 25000:
        return None
    gid = game.get("id")
    if gid is None:
        return None
    daily_raw = game.get("daily_visits") or []
    try:
        daily_raw = [float(x) for x in daily_raw]
    except (TypeError, ValueError):
        daily_raw = []
    full_history = len(daily_raw) == 14
    daily = [0.0] * max(0, 14 - len(daily_raw)) + daily_raw[-14:]
    age = int(_num(game.get("days_since_release"), 1.0))
    if age < 1:
        age = 1
    last7 = daily[-7:]
    n = max(1, min(7, age))
    window = daily[-n:]
    med = statistics.median(window)
    if med > 0:
        cap = 2.5 * med
        rate = sum(min(x, cap) for x in window) / len(window)
    else:
        rate = sum(window) / len(window)
    mean_w = sum(window) / len(window)
    if age >= 7:
        ys = [math.log(x + 1.0) for x in last7]
        my = sum(ys) / 7.0
        den = 28.0
        b = sum((x - 3.0) * (y - my) for x, y in enumerate(ys)) / den
        weekly = math.exp(clamp(7.0 * b, math.log(0.25), math.log(MULT_CAP)))
        mult = clamp(weekly, 0.3, MULT_CAP) ** MULT_EXP
        trend = clamp((weekly - 0.5) / 1.5, 0.0, 1.0)
        steps = [last7[i] >= last7[i - 1] for i in range(1, 7)]
        mx7 = max(last7) if max(last7) > 0 else 1.0
        last3 = sum(last7[-3:]) / 3.0 / mx7
        mult *= math.exp(-DECAY_K * max(0.0, DECAY_BASE - last3))
        if last7[-1] / mx7 < VETO_RATIO:
            mult *= VETO_MULT
    else:
        weekly = 1.0
        mult = YOUNG_MULT
        trend = clamp((last7[-1] / max(rate, 1.0) - 0.5) / 1.5, 0.0, 1.0)
        steps = [window[i] >= window[i - 1] for i in range(1, len(window))]
    consistency = 0.5 + 0.5 * (sum(steps) / len(steps) if steps else 0.5)
    spike_ratio = max(window) / max(mean_w, 1.0)
    spike_penalty = math.exp(-0.35 * max(0.0, spike_ratio - 4.0))
    projected30 = 30.0 * rate * mult
    if projected30 > 2000000.0:
        projected30 = 2000000.0
    projected_total = visits + projected30
    required = (100000.0 - visits) / 30.0
    coverage = clamp(rate * mult / max(required, 1.0), 0.0, 1.0)
    projection = clamp((projected_total - 50000.0) / 50000.0, 0.0, 1.0)
    fav_rate = clamp(min(_num(game.get("favorites"), 0.0), visits) / max(visits, 1.0), 0.0, 1.0)
    fav_prior = clamp(1.0 - abs(fav_rate - FAV_CENTER) / FAV_CENTER, 0.0, 1.0)
    session = _num(game.get("avg_session_min"), SES_CENTER)
    session_prior = clamp(1.0 - abs(session - SES_CENTER) / SES_CENTER, 0.0, 1.0)
    if age <= 3:
        age_factor = 0.85
    elif age <= 7:
        age_factor = 0.95
    elif age >= 90:
        age_factor = 0.95
    else:
        age_factor = 1.0
    return {
        "id": str(gid),
        "age": age,
        "rate": rate,
        "projected_total": projected_total,
        "coverage": coverage,
        "projection": projection,
        "trend": trend,
        "consistency": consistency,
        "fav_prior": fav_prior,
        "session_prior": session_prior,
        "spike_penalty": spike_penalty,
        "age_factor": age_factor,
        "full_history": full_history,
        "daily": daily,
        "visits": visits,
    }


def rank_snapshot(data):
    """Return the ranked list of game ids for one parsed snapshot."""
    if isinstance(data, dict):
        games = data.get("games") or []
    elif isinstance(data, list):
        games = data
    else:
        games = []
    if not isinstance(games, list):
        games = []
    # Platform drift: median log growth of established games with a full
    # 14-day history.  No established games -> neutral drift 0.
    drifts = []
    for game in games:
        if not isinstance(game, dict):
            continue
        if _num(game.get("days_since_release"), 0.0) < 14:
            continue
        if _num(game.get("visits"), 0.0) < 1000:
            continue
        daily = game.get("daily_visits") or []
        if len(daily) != 14:
            continue
        try:
            vals = [float(x) for x in daily]
        except (TypeError, ValueError):
            continue
        drifts.append(math.log((sum(vals[-7:]) + 1.0) / (sum(vals[-14:-7]) + 1.0)))
    drift = statistics.median(drifts) if drifts else 0.0
    drift_term = clamp(0.5 + drift / 0.30, 0.0, 1.0)
    cands = []
    for game in games:
        if not isinstance(game, dict):
            continue
        f = _features(game)
        if f is None:
            continue
        raw = (W_PROJ * f["projection"] + W_COV * f["coverage"]
               + W_TREND * f["trend"] + W_CONS * f["consistency"]
               + W_FAV * f["fav_prior"] + W_SES * f["session_prior"]
               + W_DRIFT * drift_term)
        score = raw * f["spike_penalty"] * f["age_factor"]
        cands.append((score, f["projected_total"], f["rate"], f["age"], f["id"]))
    if not cands:
        return []
    cands.sort(key=lambda c: (-c[0], -c[1], -c[2], c[3], c[4]))
    if drift < -0.08:
        threshold, max_picks = THR_QUIET, MAX_QUIET
    elif drift > 0.08:
        threshold, max_picks = THR_VIRAL, MAX_VIRAL
    else:
        threshold, max_picks = THR_NORMAL, MAX_NORMAL
    top_score = cands[0][0]
    if (drift < EMPTY_DRIFT and top_score < EMPTY_TOP
            and not any(c[1] >= EMPTY_PROJ for c in cands)):
        return []
    picks = [c[4] for c in cands if c[0] >= threshold][:max_picks]
    if not picks and top_score >= FALLBACK_TOP:
        picks = [cands[0][4]]
    return picks


def write_answer(path, ranked):
    """Write {"ranked": [...]} as UTF-8 JSON, file mode 0644."""
    payload = (json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.fchmod(fd, 0o644)
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            view = view[written:]
    finally:
        os.close(fd)


def process_file(in_path, out_path):
    with open(in_path, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    write_answer(out_path, rank_snapshot(data))


def scan_dir(in_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    for entry in sorted(os.scandir(in_dir), key=lambda e: e.name):
        if not entry.is_file() or not entry.name.endswith(".in"):
            continue
        stem = entry.name[:-3]
        process_file(entry.path, os.path.join(out_dir, stem + ".out"))


def main(argv):
    if len(argv) == 3:
        process_file(argv[1], argv[2])
        return 0
    if len(argv) == 1:
        if os.path.isdir("/input"):
            scan_dir("/input", "/output")
            return 0
        text = sys.stdin.read()
        if text.strip():
            data = json.loads(text)
            sys.stdout.write(json.dumps({"ranked": rank_snapshot(data)}) + "\n")
            return 0
        return 0
    sys.stderr.write("usage: main.py [<input> <output>]\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
