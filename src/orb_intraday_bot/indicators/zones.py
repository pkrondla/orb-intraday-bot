"""Session zone (OR vs R1/S1) and price-region zone (entry vs R1/S1).

`classify_zone_from_or` locks the **direction filter** once ORH and ORL are known:
- Whole OR above R1 (ORL > R1) → bullish (no shorts)
- Whole OR below S1 (ORH < S1) → bearish (no longs)
- Everything else → neutral

`classify_zone(price, …)` is the **price region at signal time** for T1/T2
(Option A): entry > R1 → bullish targets; entry < S1 → bearish; else neutral.
"""

from __future__ import annotations

from orb_intraday_bot.core.models import Zone
from orb_intraday_bot.indicators.pivots import Pivots


def classify_zone(price: float, pivots: Pivots) -> Zone:
    """Price vs R1/S1 at signal time (Option A): drives T1/T2, not the OR direction filter.

    - price > R1 → bullish targets
    - price < S1 → bearish targets
    - else → neutral targets (T2 from {ORL, ORH, P, S1, R1})
    """
    if price > pivots.r1:
        return Zone.BULLISH
    if price < pivots.s1:
        return Zone.BEARISH
    return Zone.NEUTRAL


def classify_zone_from_or(orh: float, orl: float, pivots: Pivots) -> Zone:
    """Session zone from the opening-range band vs R1 / S1 (whole OR only)."""
    hi, lo = max(orh, orl), min(orh, orl)
    if lo > pivots.r1:
        return Zone.BULLISH
    if hi < pivots.s1:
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
