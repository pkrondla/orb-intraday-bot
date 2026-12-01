"""Pivot-zone rules (spec section 4).

Pivots are reference. OR setups are taken in every zone. There is no hard block on
**aggressive** entries (Case 1/2 follow-ups, consolidation breakout) in the neutral
band (R1 to S1). The notes' "no aggressive trading in neutral" means a short first
target: those entries use T1 at 1R and the normal T2 runner (capped at R1/S1), with
normal risk-based lot sizing. Standard reverse-retest and other non-aggressive
entries are unchanged.

When a standard entry whose notes do not name a target is taken in the neutral zone,
`plan_targets` uses the nearest in-zone pivot (T2 is T1 ± OR-range or the next
in-zone pivot, capped at R1/S1). A bear trap still targets ORH and a bull trap ORL.
Structure trades keep the 35-point pivot target in every zone.

The zone is read from the close of the signal candle. Rejections or bounces from
R2, R4, S2, S4 are not a separate setup: they still need an OR pattern, and a
target with no room is rejected by the target plan.
"""

from __future__ import annotations

from orb_intraday_bot.core.models import Zone
from orb_intraday_bot.core.signals import SetupSignal


def zone_block_reason(signal: SetupSignal, zone: Zone) -> str | None:
    """Return a rejection reason, or None when the zone allows the signal.

    Neutral no longer bans aggressive setups; they use T1 at 1R instead.
    """
    _ = signal, zone
    return None
