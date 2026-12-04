# Undervisited Radar — Rank the Next Roblox Breakout

Entry for the make.fun bounty "Undervisited Radar: Rank the Next Roblox
Breakout". A single-file Python 3.13 (standard library only) program that
reads one simulated snapshot of game records and writes a ranked shortlist
of at most 10 eligible games (under 25,000 visits) most likely to reach
100,000 visits within 30 days, likeliest first.

## How it works

### 1. Week kind from platform drift

Each snapshot is one of four week kinds (nothing broke out / quiet /
normal / viral), and the kind shows in platform-wide drift. For established
games (25,000+ visits) and for eligible games separately, the program takes
the median per-game ratio of second-half to first-half daily visits; the
average of the two medians is a drift index `D`. Thresholds on `D` give the
week kind, which sets the shortlist length:

| Week kind | Drift index | Shortlist length |
|---|---|---|
| nothing broke out | `D < 0.93` | 0 (empty list — the only scoring answer) |
| quiet | `0.93 ≤ D < 1.01` | up to 3 |
| normal | `1.01 ≤ D < 1.21` | up to 6 |
| viral | `D ≥ 1.21` | up to 10 |

On the 12 practice snapshots the drift index separates the kinds cleanly
(nothing: 0.87–0.91, quiet: 0.95–0.98, normal: 1.03–1.09, viral: 1.29–1.35),
and all 12 week kinds are classified correctly.

### 2. Per-game score

For each eligible game the program computes:

- **Robust recent level** — a blend of the median of the last 3 and last 5
  active days, so a single spike day cannot dominate the level.
- **Daily log-growth** — a blend of the full-window slope of log daily
  visits and the recent-window slope (taken on a 3-day rolling median to
  resist spikes), capped at 0.18/day.
- **Staying power** — a 0–1 estimate from favorites share and average
  session length.
- **30-day projection** — the level grows at the estimated rate for a
  staying-power-dependent number of days (about 12–22 days), then holds
  flat. The base score is `log(projected total / 100000)`.
- **Shape penalties** — for spike patterns (peak far above the recent
  median, one day dominating the last week, last day already faded from
  the peak) and for old games.
- **Young launches** (≤ 4 active days) — the observed slope is mostly
  noise, so a launch-growth prior scaled by staying power is used instead,
  with a penalty for implausibly high first-day levels (launch spikes that
  fade). Flat older games with high staying power receive a small bonus.

Games scoring above the threshold are listed best-first up to the week-kind
cap; ties break on game id, so repeated runs write identical bytes. Names,
creators, ids and dates carry no signal in this task and are not used.

### 3. Contract

- Input: `$MAKEFUN_INPUT_DIR/<id>.in` (default `/input`), one JSON object
  `{"snapshot_date": ..., "games": [...]}`. Handles both the 14-day hidden
  records and the 7-day example records (no creator field).
- Output: `$MAKEFUN_OUTPUT_DIR/<id>.out` (default `/output`) containing
  `{"ranked": [...]}` — at most 10 unique eligible game ids, or an empty
  list.
- Deterministic, no network, no randomness. Any unreadable input yields an
  empty list rather than a crash.

## Run

```sh
MAKEFUN_INPUT_DIR=/input MAKEFUN_OUTPUT_DIR=/output python3 main.py
```

## Validation (public examples)

Scored with the official formula from the kit's checker (a pick at rank *i*
earns `1/log2(i+1)` if it broke out; divided by the same sum over
`max(#picks, min(#breakouts, 10))` ranks; empty list scores 1 iff nothing
broke out). Parameters were tuned on the 12 practice snapshots only.

| Case | Week kind (true → predicted) | Score | Dev bar | Passes 0.2 / 0.4 / 0.6 |
|---|---|---|---|---|
| ex1 | example → quiet | 1.0000 | 1.0 | yes / yes / yes |
| p01 | quiet → quiet | 0.6131 | 0.4 | yes / yes / yes |
| p02 | quiet → quiet | 0.6131 | 0.4 | yes / yes / yes |
| p03 | quiet → quiet | 0.7654 | 0.4 | yes / yes / yes |
| p04 | normal → normal | 0.4197 | 0.4 | yes / yes / no |
| p05 | normal → normal | 0.6367 | 0.4 | yes / yes / yes |
| p06 | normal → normal | 0.5546 | 0.4 | yes / yes / no |
| p07 | viral → viral | 0.6353 | 0.4 | yes / yes / yes |
| p08 | viral → viral | 0.9337 | 0.4 | yes / yes / yes |
| p09 | viral → viral | 0.7315 | 0.4 | yes / yes / yes |
| p10 | none → none | 1.0000 | 0.4 | yes / yes / yes |
| p11 | none → none | 1.0000 | 0.4 | yes / yes / yes |
| p12 | none → none | 1.0000 | 0.4 | yes / yes / yes |

- 13/13 public examples pass their dev bars; 11/13 also pass a 0.6 bar.
- Leave-one-case-out retuning (fit on 11 practice snapshots, score the
  held-out one) gives a mean held-out score of 0.73, with 12/12 held-out
  cases at ≥ 0.4 and 9/12 at ≥ 0.6, so the design is not memorising the
  practice set. Some breakouts are flat at the snapshot and only rise
  afterwards; those are not identifiable from the snapshot by design.
- Two consecutive runs over all examples write byte-identical outputs.
- Timing: worst single case 0.055 s wall time including interpreter start
  (337-game practice snapshot and a synthetic 340-game snapshot), against
  a 2 s per-test cap.

## Files

- `main.py` — the entry program (entrypoint at repo root).
- `LICENSE` — MIT.
- `README.md` — this file.
