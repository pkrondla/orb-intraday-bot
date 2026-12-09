"""Operator-facing labels for setups and pattern events (Telegram / status text)."""

from __future__ import annotations

from orb_intraday_bot.core.signals import PatternKind, Setup

_STRUCTURE_LABEL = "STRUCTURE_WHIPSAW · structure (2LL/3LL/2HH/3HH)"
_ADDITIONAL_LABEL = "ADDITIONAL_WHIPSAW · additional (ORB/Case/trap follow-up)"


def format_setup_name(setup: Setup | str) -> str:
    """Operator-facing setup name. Whipsaws always say structure vs additional."""
    value = setup.value if isinstance(setup, Setup) else str(setup)
    if value == Setup.STRUCTURE_WHIPSAW.value:
        return _STRUCTURE_LABEL
    if value == Setup.ADDITIONAL_WHIPSAW.value:
        return _ADDITIONAL_LABEL
    return value


def format_pattern_kind(kind: PatternKind | str) -> str:
    """Operator-facing pattern event. Whipsaw tracker events are additional only."""
    value = kind.value if isinstance(kind, PatternKind) else str(kind)
    if value == PatternKind.WHIPSAW_CANCELLED.value:
        return "WHIPSAW_CANCELLED · additional (follow-up tracker)"
    if value == PatternKind.WHIPSAW_REJECTION.value:
        return "WHIPSAW_REJECTION · additional (follow-up tracker)"
    return value
