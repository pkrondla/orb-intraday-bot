"""Pre-trade option fill-quality checks (ask slip and ask-based R:R).

The futures plan is unchanged. These gates use the live ask against the *planned*
option SL / T1 (frozen at signal). A worse ask inflates risk and shrinks reward the
same way a worse fill does on the open card.
"""

from __future__ import annotations


def ask_slip_points(ask: float, plan_entry: float) -> float:
    """Option points the live ask sits above the planned entry premium."""
    return round(ask - plan_entry, 4)


def ask_option_rr(ask: float, plan_sl: float, plan_t1: float) -> float | None:
    """Reward/risk if we buy at `ask` and keep the planned option SL and T1.

    Returns None when risk is not positive (ask already at or through the plan SL).
    """
    risk = ask - plan_sl
    reward = plan_t1 - ask
    if risk <= 1e-9:
        return None
    return reward / risk


def entry_quality_denial(
    *,
    ask: float,
    plan_entry: float,
    plan_sl: float,
    plan_t1: float,
    max_slip_points: float,
    min_rr: float,
    delta_out_of_band: bool,
    reject_delta_out_of_band: bool,
) -> str | None:
    """Reason to veto the entry, or None when the ask is acceptable."""
    if reject_delta_out_of_band and delta_out_of_band:
        return "delta out of band"
    slip = ask_slip_points(ask, plan_entry)
    if max_slip_points > 0 and slip > max_slip_points + 1e-9:
        return f"ask slip {slip:.2f} pts (max {max_slip_points:g})"
    if min_rr > 0:
        rr = ask_option_rr(ask, plan_sl, plan_t1)
        if rr is None:
            return "ask option R:R n/a (ask through plan SL)"
        if rr + 1e-9 < min_rr:
            return f"ask option R:R {rr:.2f} (min {min_rr:g})"
    return None
