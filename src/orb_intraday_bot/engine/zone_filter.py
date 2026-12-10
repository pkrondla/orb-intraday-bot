"""Pivot-zone rules from OR location (spec section 4).

The session zone is fixed from where the opening range sits vs R1/S1 (whole OR
only). It gates direction only:

- Bullish (whole OR above R1): no shorts
- Bearish (whole OR below S1): no longs
- Neutral: both directions

T1/T2 use the price region at signal time (entry vs R1/S1), not this OR zone.
"""

from __future__ import annotations

from orb_intraday_bot.core.models import Direction, Zone
from orb_intraday_bot.core.signals import SetupSignal


def zone_block_reason(signal: SetupSignal, zone: Zone) -> str | None:
    """Return a rejection reason, or None when the zone allows the signal."""
    if zone is Zone.BULLISH and signal.direction is Direction.SHORT:
        return "bullish zone (OR above R1): no shorts"
    if zone is Zone.BEARISH and signal.direction is Direction.LONG:
        return "bearish zone (OR below S1): no longs"
    return None
