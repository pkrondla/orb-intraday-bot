"""Target plan by session zone (OR location).

Neutral (every setup, scalp & run):
  T1 = 1.25R, T2 = nearest of {ORL, ORH, P, S1, R1} beyond T1 (else T2 = T1).

Bullish (longs):
  T1 = nearest of {ORL, ORH, R2, R3, R4} at least 1R ahead; else reject.
  T2 = next level in that set beyond T1 (else T2 = T1).

Bearish (shorts):
  T1 = nearest of {ORL, ORH, S2, S3, S4} at least 1R ahead; else reject.
  T2 = next level in that set beyond T1 (else T2 = T1).

R is the trade's futures stop distance (`one_r`, usually 35). Levels behind the
entry or closer than `min_stop_points` from T1 (for T2) are skipped.

Both levels fire when the futures extreme comes within `t2_proximity_points`
(default 3). Booking (80/20) is applied in the option plan, not here.
"""

from __future__ import annotations

from dataclasses import dataclass

from orb_intraday_bot.config.settings import StopsConfig
from orb_intraday_bot.core.models import Direction, Zone
from orb_intraday_bot.core.signals import SetupSignal
from orb_intraday_bot.core.ticks import futures_quote
from orb_intraday_bot.indicators.pivots import Pivots
from orb_intraday_bot.risk.stops import PlanError

_NEUTRAL_T1_R = 1.25
_NEUTRAL_T2_NAMES = ("ORL", "ORH", "P", "S1", "R1")
_BULLISH_NAMES = ("ORL", "ORH", "R2", "R3", "R4")
_BEARISH_NAMES = ("ORL", "ORH", "S2", "S3", "S4")


@dataclass(frozen=True, slots=True)
class TargetPlan:
    t1: float
    t2: float
    t1_points: float
    t2_points: float
    t1_basis: str
    t2_basis: str


def plan_targets(
    signal: SetupSignal,
    pivots: Pivots | None,
    orh: float | None,
    orl: float | None,
    stops: StopsConfig,
    t1_max_points: float | None = None,
    zone: Zone | None = None,
    one_r: float | None = None,
) -> TargetPlan:
    _ = t1_max_points  # retired: T1 is not pulled in to a max distance
    r = float(one_r if one_r is not None else stops.hard_stop_points)
    if r <= 0:
        raise PlanError("1R must be positive")
    active_zone = zone if zone is not None else Zone.NEUTRAL

    if active_zone is Zone.NEUTRAL:
        return _neutral_targets(signal, pivots, orh, orl, stops, r)
    if active_zone is Zone.BULLISH:
        return _level_targets(
            signal, pivots, orh, orl, stops, r, _BULLISH_NAMES, "bullish",
        )
    if active_zone is Zone.BEARISH:
        return _level_targets(
            signal, pivots, orh, orl, stops, r, _BEARISH_NAMES, "bearish",
        )
    raise PlanError(f"unknown zone {active_zone!r}")


def _neutral_targets(
    signal: SetupSignal,
    pivots: Pivots | None,
    orh: float | None,
    orl: float | None,
    stops: StopsConfig,
    one_r: float,
) -> TargetPlan:
    long = signal.direction is Direction.LONG
    d = 1.0 if long else -1.0
    entry = futures_quote(signal.entry_price)
    t1 = futures_quote(entry + d * _NEUTRAL_T1_R * one_r)
    t1_label = f"1.25R ({_NEUTRAL_T1_R * one_r:g} pts)"

    ahead = _named_levels_ahead(
        _NEUTRAL_T2_NAMES, pivots, orh, orl, entry, d, beyond=t1, floor=stops.min_stop_points,
    )
    if not ahead:
        return _plan(entry, t1, t1, t1_label, t1_label, stops.min_stop_points)
    name, price = min(ahead, key=lambda item: (item[1] - t1) * d)
    return _plan(entry, t1, price, t1_label, name, stops.min_stop_points)


def _level_targets(
    signal: SetupSignal,
    pivots: Pivots | None,
    orh: float | None,
    orl: float | None,
    stops: StopsConfig,
    one_r: float,
    names: tuple[str, ...],
    zone_label: str,
) -> TargetPlan:
    long = signal.direction is Direction.LONG
    d = 1.0 if long else -1.0
    entry = futures_quote(signal.entry_price)
    floor = stops.min_stop_points

    # T1: nearest named level at least 1R ahead.
    t1_candidates = _named_levels_ahead(
        names, pivots, orh, orl, entry, d, beyond=entry, floor=one_r,
    )
    if not t1_candidates:
        raise PlanError(
            f"{zone_label} zone: no level at least {one_r:g} pts in front of "
            f"the entry {entry:.1f}"
        )
    t1_name, t1 = min(t1_candidates, key=lambda item: (item[1] - entry) * d)

    # T2: next named level beyond T1 (same set), with min room from T1.
    t2_candidates = _named_levels_ahead(
        names, pivots, orh, orl, entry, d, beyond=t1, floor=floor,
    )
    # Prefer the next level in price order among the full set past T1.
    if not t2_candidates:
        return _plan(entry, t1, t1, t1_name, t1_name, floor)
    t2_name, t2 = min(t2_candidates, key=lambda item: (item[1] - t1) * d)
    return _plan(entry, t1, t2, t1_name, t2_name, floor)


def _named_levels_ahead(
    names: tuple[str, ...],
    pivots: Pivots | None,
    orh: float | None,
    orl: float | None,
    entry: float,
    d: float,
    *,
    beyond: float,
    floor: float,
) -> list[tuple[str, float]]:
    """Named levels at least `floor` points past `beyond` in the trade direction."""
    resolved = _resolve_named(names, pivots, orh, orl)
    # One label per price; first name in `names` wins a tie.
    by_price: dict[float, str] = {}
    for name, raw in resolved:
        price = futures_quote(raw)
        by_price.setdefault(price, name)
    out: list[tuple[str, float]] = []
    for price, name in by_price.items():
        if (price - beyond) * d >= floor - 1e-9:
            out.append((name, price))
    return out


def _resolve_named(
    names: tuple[str, ...],
    pivots: Pivots | None,
    orh: float | None,
    orl: float | None,
) -> list[tuple[str, float]]:
    pivot_levels = pivots.levels() if pivots is not None else {}
    out: list[tuple[str, float]] = []
    for name in names:
        if name == "ORH":
            if orh is not None:
                out.append((name, orh))
            continue
        if name == "ORL":
            if orl is not None:
                out.append((name, orl))
            continue
        if name in pivot_levels:
            out.append((name, pivot_levels[name]))
    return out


def _plan(
    entry: float, t1: float, t2: float, t1_label: str, t2_label: str, floor: float,
) -> TargetPlan:
    entry, t1, t2 = futures_quote(entry), futures_quote(t1), futures_quote(t2)
    points = abs(t1 - entry)
    if points < floor - 1e-9:
        raise PlanError(f"target {t1_label} is only {points:.1f} pts away")
    return TargetPlan(
        t1=t1,
        t2=t2,
        t1_points=points,
        t2_points=abs(t2 - entry),
        t1_basis=t1_label,
        t2_basis=t2_label,
    )


def t2_trigger_price(
    entry: float,
    t2: float,
    *,
    long: bool,
    proximity_points: float,
    min_stop_points: float,
) -> float:
    """Futures price at which a target fires, on the 0.1 quote.

    Equal to the level when proximity is 0 or the target is too close.
    """
    entry, t2 = futures_quote(entry), futures_quote(t2)
    if proximity_points <= 0:
        return t2
    t2_pts = abs(t2 - entry)
    buf = min(proximity_points, max(0.0, t2_pts - min_stop_points))
    d = 1.0 if long else -1.0
    return futures_quote(t2 - d * buf)
