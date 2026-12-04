#!/usr/bin/env python3
"""Undervisited Radar: rank the games most likely to break out.

Reads one JSON snapshot per test from $MAKEFUN_INPUT_DIR (default /input),
writes {"ranked": [...]} to the matching file in $MAKEFUN_OUTPUT_DIR
(default /output). Python 3.13 standard library only, deterministic.

Approach
--------
1. Week kind from platform drift. For established games (>= 25k visits) and
   for eligible games, take the median per-game ratio of second-half to
   first-half daily visits. The average of the two medians separates the
   four week kinds (nothing broke out / quiet / normal / viral), which sets
   the shortlist length: 0 / 3 / 6 / 10. A nothing-week is answered with an
   empty list, the only answer that scores there.
2. Per-game score. Each eligible game gets a robust recent level (median of
   the last 3-5 active days, so one spike day cannot dominate), a daily
   log-growth rate (blend of the full-window and recent-window slopes,
   recent slope taken on a rolling median), and a staying-power estimate
   from favorites share and session length. The level is grown at that rate
   for a staying-power-dependent number of days, then held flat; the score
   is log(projected 30-day total / 100000). Penalties apply for spike shape
   (peak far above the recent median, one day dominating the week, last day
   already faded from the peak) and for old games. Very young launches
   (<= 4 active days) use a launch-growth prior scaled by staying power
   instead of their noisy observed slope, with a penalty for implausibly
   high first-day levels. Flat older games with high staying power get a
   small lottery bonus.
3. Games scoring above the threshold are listed best-first, up to the
   week-kind cap. Ties break on game id, so two runs write identical bytes.

Parameters were tuned on the 12 public practice snapshots only.
"""

import json
import math
import os
import statistics

# Week-kind thresholds on the drift index D (see week_kind).
T_NONE = 0.93
T_QUIET = 1.01
T_VIRAL = 1.21
W_EST = 0.5          # weight of the established-games median in D
CAP_QUIET = 3
CAP_NORMAL = 6
CAP_VIRAL = 10

# Per-game scoring parameters.
A_ALL = 0.704        # weight of full-window slope vs recent slope
G_CAP = 0.18         # cap on daily log-growth used in projection
DUR0 = 11.74         # growth duration (days) at staying power 0
DUR1 = 10.25         # extra growth days at staying power 1
W_MED5 = 0.20        # weight of median-of-5 in the robust level (recent 3 days dominate)
YG0 = 0.031          # young-launch growth prior at staying power 0
YG1 = 0.047          # extra young-launch growth at staying power 1
YOUNG_HI_THR = 1205.0
YOUNG_HI_PEN = 0.852
SPIKE_PEN = 1.632
SPIKE_THR = 2.517
SHARE_PEN = 3.360
SHARE_THR = 0.561
FADE_PEN = 0.792
FADE_THR = 0.557
AGE_PEN = 0.349
AGE_THR = 36.0
STAY_W = 0.229
LOT_W = 0.469
SCORE_THR = 0.092


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def med(xs):
    return statistics.median(xs) if xs else 0.0


def clip(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def slope_log(vals):
    """Least-squares slope of log1p(daily visits) over nonzero days."""
    pts = [(i, math.log1p(v)) for i, v in enumerate(vals) if v > 0]
    if len(pts) < 3:
        return 0.0
    mx = mean([p[0] for p in pts])
    my = mean([p[1] for p in pts])
    den = sum((p[0] - mx) ** 2 for p in pts)
    if den <= 0:
        return 0.0
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / den


def rolling_med(vals, w=3):
    if len(vals) < w:
        return list(vals)
    return [med(vals[i:i + w]) for i in range(len(vals) - w + 1)]


def week_kind(games):
    """Classify the week from platform-wide drift of daily visits."""
    def medratio(gs):
        rs = []
        for g in gs:
            dv = g.get("daily_visits") or []
            h = len(dv) // 2
            if h < 2:
                continue
            a = sum(dv[:h])
            b = sum(dv[h:])
            if a >= 100:
                rs.append(b / a)
        return med(rs) if len(rs) >= 8 else None

    est = [g for g in games if (g.get("visits") or 0) >= 25000]
    elig = [g for g in games if (g.get("visits") or 0) < 25000]
    em = medratio(est)
    lm = medratio(elig)
    if em is None and lm is None:
        d = 1.0
    elif em is None:
        d = lm
    elif lm is None:
        d = em
    else:
        d = W_EST * em + (1 - W_EST) * lm
    if d < T_NONE:
        return "none"
    if d < T_QUIET:
        return "quiet"
    if d < T_VIRAL:
        return "normal"
    return "viral"


def game_score(g):
    """Score one eligible game; higher means likelier to reach 100k visits."""
    dv = list(g.get("daily_visits") or [])
    visits = g.get("visits") or 0
    age = g.get("days_since_release") or 1
    if not dv:
        return -1e9
    # Drop pre-release zero days.
    lead = 0
    while lead < len(dv) - 1 and dv[lead] == 0:
        lead += 1
    act = dv[lead:] or dv
    nact = len(act)

    fav = (g.get("favorites") or 0) / visits if visits else 0.0
    sess = g.get("avg_session_min") or 0.0
    stay = 0.5 * clip((fav - 0.015) / 0.09, 0, 1) + 0.5 * clip((sess - 4) / 22, 0, 1)

    g_all = slope_log(act)
    rec = act[-7:]
    g_rec = slope_log(rolling_med(rec)) if len(rec) >= 5 else slope_log(rec)

    if nact <= 4:
        # Young launch: the observed slope is mostly noise; use a prior.
        gr = YG0 + YG1 * stay
        if nact >= 3:
            gr = 0.5 * gr + 0.5 * clip(g_all, -0.05, G_CAP)
        level = mean(act[-2:]) if nact >= 2 else float(act[-1])
    else:
        gr = A_ALL * g_all + (1 - A_ALL) * g_rec
        level = (1 - W_MED5) * med(act[-3:]) + W_MED5 * med(act[-5:])
    gr = clip(gr, -0.03, G_CAP)

    win7 = act[-7:]
    spike = max(win7) / max(med(win7), 1.0)
    share7 = max(win7) / sum(win7) if sum(win7) > 0 else 0.0
    fade = act[-1] / max(win7) if max(win7) > 0 else 0.0

    # Project 30 days: grow for a staying-power-dependent duration, then flat.
    dur = DUR0 + DUR1 * stay
    proj = float(visits)
    cur = float(level)
    eg = math.exp(gr)
    for t in range(1, 31):
        if t <= dur:
            cur *= eg
        proj += cur

    s = math.log(max(proj, 1.0) / 100000.0)
    if spike > SPIKE_THR:
        s -= SPIKE_PEN * math.log(spike / SPIKE_THR)
    if share7 > SHARE_THR:
        s -= SHARE_PEN * (share7 - SHARE_THR)
    s -= FADE_PEN * max(0.0, FADE_THR - fade)
    if age > AGE_THR:
        s -= AGE_PEN * math.log(age / AGE_THR)
    s += STAY_W * (stay - 0.5)
    if nact <= 4 and level > YOUNG_HI_THR:
        s -= YOUNG_HI_PEN * math.log(level / YOUNG_HI_THR)
    if g_all < 0.03 and age >= 14:
        s += LOT_W * stay * clip(math.log(max(visits, 1) / 8000.0), 0.0, 1.2)
    return s


def clean_dv(dv):
    """Coerce a daily_visits field to a list of non-negative floats.

    Non-numeric entries (nulls, strings, bools) become 0 and negative
    values are clipped to 0, so downstream sums/medians never raise on
    a malformed snapshot field.
    """
    if not isinstance(dv, (list, tuple)):
        return []
    out = []
    for v in dv:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            out.append(0.0)
        else:
            out.append(float(v) if v > 0 else 0.0)
    return out


def rank_snapshot(snap):
    if not isinstance(snap, dict):
        return []
    games = [g for g in (snap.get("games") or []) if isinstance(g, dict)]
    for g in games:
        g["daily_visits"] = clean_dv(g.get("daily_visits"))
    kind = week_kind(games)
    if kind == "none":
        return []
    scored = []
    for g in games:
        gid = g.get("id")
        visits = g.get("visits")
        if not isinstance(gid, str) or not isinstance(visits, (int, float)):
            continue
        if visits >= 25000:
            continue
        scored.append((game_score(g), gid))
    scored.sort(key=lambda x: (-x[0], x[1]))
    cap = {"quiet": CAP_QUIET, "normal": CAP_NORMAL, "viral": CAP_VIRAL}[kind]
    return [gid for s, gid in scored if s > SCORE_THR][:cap]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".in"):
            continue
        out_path = os.path.join(out_dir, name[:-3] + ".out")
        try:
            with open(os.path.join(in_dir, name), encoding="utf-8-sig") as f:
                snap = json.load(f)
            ranked = rank_snapshot(snap)
        except Exception:
            ranked = []
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
