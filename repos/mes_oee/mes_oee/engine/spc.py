"""Machine consistency analytics and basic statistical process control.

Everything here produces *statistical warnings*. A warning means "this pattern
is unlikely to be random variation -- look at the machine". It is never a
confirmed fault: a fault is confirmed only by a machine-issue record raised by a
person (or a fault code from a real controller).
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass, field, asdict
from typing import Any, Sequence

STATISTICAL_WARNING = "STATISTICAL_WARNING"
CONFIRMED_FAULT = "CONFIRMED_FAULT"


@dataclass
class SPCThresholds:
    min_observations: int = 25            # individual points (I-MR) or subgroups (X-bar) before rules apply
    subgroup_size: int = 5                # consecutive cycles per X-bar subgroup
    run_length: int = 8                   # Nelson rule 2: n points on one side of the centre line
    trend_length: int = 6                 # Nelson rule 3: n points steadily rising or falling
    cv_warning: float = 0.15              # cycle-time coefficient of variation
    stoppages_per_hour_warning: float = 2.0
    recurring_reason_count: int = 3       # same unplanned reason this many times = recurring
    min_periods_for_p_chart: int = 5


@dataclass
class Signal:
    kind: str                 # e.g. "BEYOND_CONTROL_LIMITS"
    message: str
    level: str = STATISTICAL_WARNING
    index: int | None = None
    value: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Descriptive:
    n: int
    mean: float | None
    minimum: float | None
    maximum: float | None
    stdev: float | None
    cv: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def describe(values: Sequence[float]) -> Descriptive:
    n = len(values)
    if n == 0:
        return Descriptive(0, None, None, None, None, None)
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if n > 1 else None
    cv = (sd / mean) if (sd is not None and mean) else None
    return Descriptive(n, mean, min(values), max(values), sd, cv)


@dataclass
class IMRChart:
    """Individuals / moving-range control chart (d2 = 1.128 for n=2 => 3/d2 = 2.66)."""

    centre: float | None
    ucl: float | None
    lcl: float | None
    mr_bar: float | None
    n: int
    evaluated: bool
    signals: list[Signal] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["signals"] = [s.to_dict() for s in self.signals]
        return d


def _nelson(values: Sequence[float], centre: float, ucl: float, lcl: float,
            th: SPCThresholds, label: str = "observation") -> list[Signal]:
    """Nelson rules 1-3: beyond limits, a run on one side, a steady trend."""
    out: list[Signal] = []
    n = len(values)
    for i, v in enumerate(values):
        if v > ucl or v < lcl:
            out.append(Signal("BEYOND_CONTROL_LIMITS", f"{label} {i + 1} = {v:.3f} outside [{lcl:.3f}, {ucl:.3f}]",
                              index=i, value=v))
    side_run, last_side = 0, 0
    for i, v in enumerate(values):
        side = 1 if v > centre else (-1 if v < centre else 0)
        side_run = side_run + 1 if side and side == last_side else (1 if side else 0)
        last_side = side
        if side_run == th.run_length:
            out.append(Signal("RUN_ONE_SIDE", f"{th.run_length} consecutive {label}s "
                              f"{'above' if side > 0 else 'below'} the centre line ending at {i + 1}",
                              index=i, value=v))
    trend, direction = 1, 0
    for i in range(1, n):
        d = 1 if values[i] > values[i - 1] else (-1 if values[i] < values[i - 1] else 0)
        trend = trend + 1 if d and d == direction else (2 if d else 1)
        direction = d
        if trend == th.trend_length:
            out.append(Signal("TREND", f"{th.trend_length} consecutive {'rising' if d > 0 else 'falling'} "
                              f"{label}s ending at {i + 1}", index=i, value=values[i]))
    return out


# X-bar/R constants by subgroup size (A2, D3, D4).
_XBAR_R = {2: (1.880, 0, 3.267), 3: (1.023, 0, 2.574), 4: (0.729, 0, 2.282), 5: (0.577, 0, 2.114),
           6: (0.483, 0, 2.004), 7: (0.419, 0.076, 1.924), 8: (0.373, 0.136, 1.864)}


def xbar_r_chart(values: Sequence[float], th: SPCThresholds | None = None) -> dict[str, Any]:
    """X-bar / R chart over consecutive subgroups of ``th.subgroup_size`` cycles.

    Averaging subgroups makes the chart robust to the skewed distribution of
    cycle times (a cycle can be much slower than ideal, never much faster),
    which would make an individuals chart raise false alarms.
    """
    th = th or SPCThresholds()
    k = th.subgroup_size
    if k not in _XBAR_R:
        raise ValueError(f"subgroup_size must be 2-8, got {k}")
    groups = [values[i:i + k] for i in range(0, len(values) - k + 1, k)]
    if len(groups) < 2:
        return {"subgroup_size": k, "subgroups": len(groups), "evaluated": False, "centre": None,
                "ucl": None, "lcl": None, "r_bar": None, "r_ucl": None, "means": [], "signals": []}
    a2, d3, d4 = _XBAR_R[k]
    means = [statistics.fmean(g) for g in groups]
    ranges = [max(g) - min(g) for g in groups]
    centre, r_bar = statistics.fmean(means), statistics.fmean(ranges)
    ucl, lcl = centre + a2 * r_bar, centre - a2 * r_bar
    evaluated = len(groups) >= th.min_observations
    signals: list[Signal] = []
    if evaluated:
        signals = _nelson(means, centre, ucl, lcl, th, "subgroup")
        for i, r in enumerate(ranges):
            if r > d4 * r_bar or r < d3 * r_bar:
                signals.append(Signal("RANGE_OUT_OF_CONTROL",
                                      f"subgroup {i + 1} range {r:.3f} outside [{d3 * r_bar:.3f}, {d4 * r_bar:.3f}]",
                                      index=i, value=r))
    return {"subgroup_size": k, "subgroups": len(groups), "evaluated": evaluated, "centre": centre,
            "ucl": ucl, "lcl": lcl, "r_bar": r_bar, "r_ucl": d4 * r_bar, "means": means,
            "signals": [x.to_dict() for x in signals]}


def imr_chart(values: Sequence[float], th: SPCThresholds | None = None,
              baseline: Sequence[float] | None = None) -> IMRChart:
    """Build an I-MR chart. Limits come from ``baseline`` if given, else from ``values``."""
    th = th or SPCThresholds()
    base = list(baseline) if baseline is not None else list(values)
    n = len(values)
    if len(base) < 2:
        return IMRChart(None, None, None, None, n, False)
    centre = statistics.fmean(base)
    mrs = [abs(b - a) for a, b in zip(base, base[1:])]
    mr_bar = statistics.fmean(mrs)
    ucl, lcl = centre + 2.66 * mr_bar, centre - 2.66 * mr_bar
    chart = IMRChart(centre, ucl, lcl, mr_bar, n, n >= th.min_observations)
    if not chart.evaluated:
        return chart

    chart.signals = _nelson(values, centre, ucl, lcl, th)
    return chart


def p_chart(defects: Sequence[int], totals: Sequence[int], th: SPCThresholds | None = None) -> dict[str, Any]:
    """Defect-rate p-chart with per-period limits p +/- 3 sqrt(p(1-p)/n)."""
    th = th or SPCThresholds()
    pairs = [(d, n) for d, n in zip(defects, totals) if n > 0]
    if not pairs:
        return {"p_bar": None, "periods": [], "evaluated": False, "signals": []}
    p_bar = sum(d for d, _ in pairs) / sum(n for _, n in pairs)
    evaluated = len(pairs) >= th.min_periods_for_p_chart
    periods, signals = [], []
    for i, (d, n) in enumerate(pairs):
        sigma = math.sqrt(p_bar * (1 - p_bar) / n)
        ucl, lcl = min(1.0, p_bar + 3 * sigma), max(0.0, p_bar - 3 * sigma)
        p = d / n
        periods.append({"p": p, "n": n, "ucl": ucl, "lcl": lcl})
        if evaluated and (p > ucl or p < lcl):
            signals.append(Signal("DEFECT_RATE_SHIFT", f"period {i + 1} defect rate {p:.1%} outside "
                                  f"[{lcl:.1%}, {ucl:.1%}]", index=i, value=p).to_dict())
    return {"p_bar": p_bar, "periods": periods, "evaluated": evaluated, "signals": signals}


def consistency_report(cycle_times: Sequence[float], unplanned_stops: Sequence[str], operating_hours: float,
                       defects_per_period: Sequence[int] = (), units_per_period: Sequence[int] = (),
                       th: SPCThresholds | None = None,
                       confirmed_faults: Sequence[str] = (),
                       output_rate_per_period: Sequence[float] | None = None) -> dict[str, Any]:
    """One machine's consistency analytics.

    ``unplanned_stops`` is a list of reason strings, one per stop occurrence.
    ``output_rate_per_period`` (a normalised rate, e.g. ideal seconds produced per
    running second) is used for output
    fluctuation so planned breaks do not look like instability; raw
    ``units_per_period`` is used when it is not given.
    ``confirmed_faults`` are references to machine-issue records; they are reported
    separately and never inferred from statistics.
    """
    th = th or SPCThresholds()
    stats = describe(cycle_times)
    chart = xbar_r_chart(list(cycle_times), th)
    signals = [Signal(**x) for x in chart["signals"]]
    if stats.n >= th.min_observations and stats.cv is not None and stats.cv > th.cv_warning:
        signals.append(Signal("HIGH_CYCLE_VARIATION",
                              f"cycle-time CV {stats.cv:.1%} exceeds {th.cv_warning:.0%}", value=stats.cv))

    freq = len(unplanned_stops) / operating_hours if operating_hours > 0 else None
    if freq is not None and freq > th.stoppages_per_hour_warning:
        signals.append(Signal("FREQUENT_STOPPAGES",
                              f"{freq:.1f} unplanned stops per operating hour "
                              f"(threshold {th.stoppages_per_hour_warning:g})", value=freq))
    counts = Counter(unplanned_stops)
    recurring = {r: c for r, c in counts.items() if c >= th.recurring_reason_count}
    for r, c in recurring.items():
        signals.append(Signal("RECURRING_DOWNTIME_REASON", f"'{r}' occurred {c} times", value=c))

    pc = p_chart(defects_per_period, units_per_period, th)
    signals.extend(Signal(**s) for s in pc["signals"])
    rates = output_rate_per_period if output_rate_per_period is not None else units_per_period
    output = describe([float(u) for u in rates])
    if output.n >= th.min_periods_for_p_chart and output.cv is not None and output.cv > th.cv_warning:
        signals.append(Signal("OUTPUT_FLUCTUATION", f"output CV {output.cv:.1%} between periods", value=output.cv))

    return {
        "cycle_time": stats.to_dict(),
        "control_chart": chart,
        "stoppages_per_hour": freq,
        "downtime_reasons": dict(counts),
        "recurring_reasons": recurring,
        "defect_p_chart": pc,
        "output_per_period": output.to_dict(),
        "sufficient_data": stats.n >= th.min_observations,
        "signals": [s.to_dict() for s in signals],
        "confirmed_faults": [{"ref": f, "level": CONFIRMED_FAULT} for f in confirmed_faults],
    }
