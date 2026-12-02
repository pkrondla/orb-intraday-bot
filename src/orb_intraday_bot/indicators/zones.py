"""Market zone from where the opening range sits relative to the pivots.

The session zone is fixed once ORH and ORL are both known. It does not flip when
price later crosses R1 or S1.

- Whole OR above R1, or majority of OR height above R1 → bullish
- Whole OR below S1, or majority of OR height below S1 → bearish
- Everything else → neutral

`classify_zone(price, …)` remains for band labels / diagnostics only.
"""

from __future__ import annotations

from orb_intraday_bot.core.models import Zone
from orb_intraday_bot.indicators.pivots import Pivots


def classify_zone(price: float, pivots: Pivots) -> Zone:
    """Price vs R1/S1. Prefer `classify_zone_from_or` for trading decisions."""
    if price > pivots.r1:
        return Zone.BULLISH
    if price < pivots.s1:
        return Zone.BEARISH
    return Zone.NEUTRAL


def classify_zone_from_or(orh: float, orl: float, pivots: Pivots) -> Zone:
    """Session zone from the opening-range band vs R1 / S1."""
    hi, lo = max(orh, orl), min(orh, orl)
    width = hi - lo
    r1, s1 = pivots.r1, pivots.s1

    if lo > r1:
        return Zone.BULLISH
    if hi < s1:
        return Zone.BEARISH

    if width <= 0:
        # Degenerate OR: treat the single price like a midpoint.
        if hi > r1:
            return Zone.BULLISH
        if hi < s1:
            return Zone.BEARISH
        return Zone.NEUTRAL

    share_above_r1 = max(0.0, hi - r1) / width
    share_below_s1 = max(0.0, s1 - lo) / width
    above = share_above_r1 > 0.5
    below = share_below_s1 > 0.5
    if above and below:
        return Zone.NEUTRAL
    if above:
        return Zone.BULLISH
    if below:
        return Zone.BEARISH
    return Zone.NEUTRAL


def band_label(price: float, pivots: Pivots) -> str:
    """A readable position such as 'R1-R2' or 'P-S1', for the per-candle report."""
    above = pivots.nearest_above(price)
    below = pivots.nearest_below(price)
    if above is None and below is not None:
        return f"above {below[0]}"
    if below is None and above is not None:
        return f"below {above[0]}"
    if above is None or below is None:
        return "n/a"
    return f"{below[0]}-{above[0]}"
