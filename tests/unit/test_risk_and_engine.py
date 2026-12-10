"""Phase 5: stop plan, target plan, sizing, zone filter, signal engine / arbiter."""

from __future__ import annotations

import pytest

from orb_intraday_bot.config.settings import (
    ArbiterConfig,
    SizingConfig,
    StopsConfig,
    StrategyConfig,
)
from orb_intraday_bot.core.models import Direction, Zone
from orb_intraday_bot.core.signals import Setup, SetupSignal, StopOn
from orb_intraday_bot.engine.signal_engine import SignalEngine
from orb_intraday_bot.engine.zone_filter import zone_block_reason
from orb_intraday_bot.indicators.pivots import Pivots, traditional_pivots
from orb_intraday_bot.risk.sizing import lots_for, risk_budget_inr
from orb_intraday_bot.risk.stops import PlanError, plan_stop
from orb_intraday_bot.risk.targets import plan_targets, t2_trigger_price
from tests.helpers import at, candle

# Narrow pivots: S5 50 S4 60 S3 70 S2 80 S1 90 P 100 R1 110 R2 120 R3 130 R4 140 R5 150
NARROW = traditional_pivots(110, 90, 100)
# Wide pivots: S2 60 S1 80 P 100 R1 120 R2 140 R3 160 R4 180
WIDE = traditional_pivots(120, 80, 100)
# R2 250, R3 300, R4 350, R5 400. The step is 50, so R3 can sit beyond 1R.
FAR = traditional_pivots(200, 100, 150)
# Neutral zone is S1 20 to R1 180, with only P between them. A long from 60
# has T1 at P (40 pts), which clears the 35-point stop.
GAP = Pivots(
    p=100, r1=180, r2=220, r3=260, r4=300, r5=340,
    s1=20, s2=0, s3=-40, s4=-80, s5=-120,
)
STOPS = StopsConfig()    # 35 hard, 10 floor


def make(
    *,
    setup: Setup = Setup.ORB_BREAKOUT,
    direction: Direction = Direction.LONG,
    entry: float = 112,
    level: float = 110,
    stop_level: float | None = 110,
    stop_on: StopOn = "close",
    target_ref: str | None = "R2",
    target_price: float | None = None,
    aggressive: bool = False,
    sign: str = "s1",
    level_name: str = "ORH",
    start_minute: int = 0,
) -> SetupSignal:
    return SetupSignal(
        setup=setup, direction=direction, level_name=level_name, level_value=level,
        candle_start=at(10, start_minute), entry_price=entry, entry_basis="test",
        sign_id=sign, stop_level=stop_level, stop_on=stop_on, target_ref=target_ref,
        target_price=target_price, aggressive=aggressive,
    )


# ---- stop plan -----------------------------------------------------------------------------
def test_orb_stop_is_35_points_plus_close_through_the_level() -> None:
    plan = plan_stop(make(entry=130, stop_level=110), STOPS)
    assert plan.stop_points == 35
    assert plan.price_stop == 95
    assert plan.close_exit_level == 110
    assert "close through ORH" in plan.basis


def test_orb_stop_still_takes_a_close_level_and_a_far_level() -> None:
    close = plan_stop(make(entry=112, stop_level=110), STOPS)
    assert close.stop_points == 35 and close.price_stop == 77 and close.close_exit_level == 110
    far = plan_stop(make(entry=160, stop_level=110), STOPS)
    assert far.stop_points == 35 and far.price_stop == 125 and far.close_exit_level == 110


def test_orb_stop_rejects_entry_already_beyond_the_level() -> None:
    with pytest.raises(PlanError, match="already beyond ORH"):
        plan_stop(make(entry=109, stop_level=110), STOPS)


def test_orb_short_stop_is_35_plus_close_through_orl() -> None:
    plan = plan_stop(
        make(direction=Direction.SHORT, entry=80, stop_level=95, level=95, level_name="ORL"),
        STOPS,
    )
    assert plan.stop_points == 35
    assert plan.price_stop == 115
    assert plan.close_exit_level == 95


def test_pivot_breakout_uses_the_same_close_or_35_stop() -> None:
    plan = plan_stop(
        make(setup=Setup.PIVOT_BREAKOUT, entry=135, stop_level=120, level=120, level_name="R2"),
        STOPS,
    )
    assert plan.stop_points == 35 and plan.price_stop == 100 and plan.close_exit_level == 120
    far = plan_stop(
        make(setup=Setup.PIVOT_BREAKOUT, entry=160, stop_level=120, level=120, level_name="R2"),
        STOPS,
    )
    assert far.stop_points == 35 and far.close_exit_level == 120


def test_additional_whipsaw_close_stop_is_35_plus_close_through() -> None:
    plan = plan_stop(
        make(setup=Setup.ADDITIONAL_WHIPSAW, entry=130, stop_level=110, stop_on="close"),
        STOPS,
    )
    assert plan.stop_points == 35
    assert plan.price_stop == 95
    assert plan.close_exit_level == 110


def test_touch_stop_levels() -> None:
    near = plan_stop(make(setup=Setup.TRAP_REVERSE_RETEST, entry=107.5, stop_level=110,
                          stop_on="touch", direction=Direction.SHORT), STOPS)
    assert near.stop_points == 10 and near.price_stop == 117.5 and near.close_exit_level is None
    mid = plan_stop(make(setup=Setup.TRAP_REVERSE_RETEST, entry=100, stop_level=80,
                          stop_on="touch"), STOPS)
    assert mid.stop_points == 20 and mid.price_stop == 80
    far = plan_stop(make(setup=Setup.TRAP_REVERSE_RETEST, entry=100, stop_level=40,
                          stop_on="touch"), STOPS)
    assert far.stop_points == 35 and far.price_stop == 65


def test_touch_stop_on_the_wrong_side_is_rejected() -> None:
    with pytest.raises(PlanError):
        plan_stop(make(setup=Setup.TRAP_REVERSE_RETEST, entry=100, stop_level=105,
                        stop_on="touch"), STOPS)


def test_stop_price_lands_on_the_futures_tenth() -> None:
    plan = plan_stop(make(entry=100.04, stop_level=None, stop_on="none"), STOPS)
    assert plan.stop_points == 35 and plan.price_stop == 65.0
    close = plan_stop(make(entry=100, stop_level=90.06, level=90.06), STOPS)
    assert close.close_exit_level == 90.1 and close.price_stop == 65.0


def test_no_structural_stop_means_hard_stop() -> None:
    plan = plan_stop(make(stop_level=None, stop_on="none"), STOPS)
    assert plan.stop_points == 35 and plan.price_stop == 112 - 35
    short = plan_stop(make(direction=Direction.SHORT, entry=100, stop_level=None,
                           stop_on="none"), STOPS)
    assert short.price_stop == 135


# ---- target plan ---------------------------------------------------------------------------
def targets(  # type: ignore[no-untyped-def]
    sig: SetupSignal,
    pivots=NARROW,
    orh=110.0,
    orl=95.0,
    zone=Zone.BULLISH,
    one_r: float | None = None,
):
    return plan_targets(sig, pivots, orh, orl, STOPS, zone=zone, one_r=one_r)


def test_t2_trigger_price_sits_a_few_points_in_front() -> None:
    assert t2_trigger_price(
        22800, 22900, long=True, proximity_points=3, min_stop_points=10
    ) == 22897
    assert t2_trigger_price(
        22800, 22700, long=False, proximity_points=3, min_stop_points=10
    ) == 22703
    assert t2_trigger_price(
        22800, 22900, long=True, proximity_points=0, min_stop_points=10
    ) == 22900


def test_t2_trigger_shrinks_so_the_level_keeps_ten_points_of_room() -> None:
    assert t2_trigger_price(
        22800, 22812, long=True, proximity_points=3, min_stop_points=10
    ) == 22810
    assert t2_trigger_price(
        22800, 22810, long=True, proximity_points=3, min_stop_points=10
    ) == 22810


def test_bullish_t2_is_nearest_level_at_least_1r_t1_is_half() -> None:
    # NARROW: R2 120, R3 130, R4 140. Entry 105 → R2 15, R3 25, R4 35 → T2 R4.
    t = targets(make(entry=105), zone=Zone.BULLISH)
    assert t.t2 == 140 and t.t2_basis == "R4"
    assert t.t1 == pytest.approx(122.5, abs=0.05)
    assert t.t1_basis == "50% to R4"


def test_bullish_t2_takes_nearest_not_the_next_level() -> None:
    # FAR: R2 250, R3 300. Entry 210 → T2 R2 (40 pts); T1 halfway (no R3 runner).
    t = targets(make(entry=210), pivots=FAR, orh=240, orl=200, zone=Zone.BULLISH)
    assert t.t2 == 250 and t.t2_basis == "R2"
    assert t.t1 == 230 and t.t1_basis == "50% to R2"


def test_bullish_rejects_when_no_level_has_1r() -> None:
    with pytest.raises(PlanError, match="no level at least"):
        targets(make(entry=115), zone=Zone.BULLISH)  # R2 only 5 pts


def test_bearish_t2_uses_s_levels_t1_is_half() -> None:
    t = targets(
        make(direction=Direction.SHORT, entry=95, level=95, stop_level=95,
             target_ref="S2", level_name="ORL"),
        zone=Zone.BEARISH,
    )
    # S2 80 is 15 pts; S3 70 is 25; S4 60 is 35 → T2 S4; T1 halfway.
    assert t.t2 == 60 and t.t2_basis == "S4"
    assert t.t1 == pytest.approx(77.5, abs=0.05)
    assert t.t1_basis == "50% to S4"


def test_bearish_t2_is_nearest_support_not_next() -> None:
    t = targets(
        make(direction=Direction.SHORT, entry=90, level=100, stop_level=100,
             target_ref="S2", level_name="ORL"),
        pivots=FAR, orh=120, orl=40, zone=Zone.BEARISH,
    )
    # FAR: S2 50 (≥35); ORL 40 is farther — not used as T2 anymore.
    assert t.t2 == 50 and t.t2_basis == "S2"
    assert t.t1 == 70 and t.t1_basis == "50% to S2"


def test_neutral_t2_is_nearest_level_at_least_1r_t1_is_half() -> None:
    # GAP: entry 60. Ahead ≥35: P 100 (40), ORH 110 (50), R1 180 → nearest P.
    sig = make(entry=60, stop_level=None, stop_on="none", target_ref="ORH")
    t = plan_targets(sig, GAP, 110, 20, STOPS, zone=Zone.NEUTRAL, one_r=35)
    assert t.t2 == 100 and t.t2_basis == "P"
    assert t.t1 == 80 and t.t1_basis == "50% to P"


def test_neutral_case1_also_uses_half_of_t2() -> None:
    sig = make(
        setup=Setup.FOLLOWUP_CASE_1, entry=60, stop_level=None, stop_on="none",
        aggressive=True, target_ref="ORH", direction=Direction.LONG,
    )
    t = plan_targets(sig, GAP, 110, 20, STOPS, zone=Zone.NEUTRAL, one_r=35)
    assert t.t2 == 100 and t.t1 == 80


def test_neutral_rejects_when_no_level_has_1r() -> None:
    # OCT26: entry near R1; R1 is only ~27 pts ahead → reject (no 1.25R fallback).
    sig = make(entry=22780.0, stop_level=22745.0, target_ref="R2")
    with pytest.raises(PlanError, match="no level at least"):
        plan_targets(sig, OCT26, 22700.0, 22444.6, STOPS, zone=Zone.NEUTRAL, one_r=35)


# 26 Oct 2026 session levels (exchange close). Neutral is S1 22390.6 .. R1 22807.1.
OCT26 = traditional_pivots(22851.5, 22435.0, 22576.6)


def test_orh_included_in_bullish_set_when_far_enough() -> None:
    # Entry 100, ORH 140 (>=35). R2 140 same price → ORH wins name order; T1 halfway.
    t = targets(make(entry=100), pivots=WIDE, orh=140, orl=90, zone=Zone.BULLISH)
    assert t.t2 == 140 and t.t2_basis == "ORH"
    assert t.t1 == 120 and t.t1_basis == "50% to ORH"


# ---- sizing --------------------------------------------------------------------------------
def test_risk_budget_and_lots() -> None:
    assert risk_budget_inr(SizingConfig()) == 5000
    assert lots_for(5000, 19.25, 65) == 3                  # floor(5000 / 1251.25)
    assert lots_for(5000, 100, 65) == 0                    # stop too wide for one lot
    assert lots_for(0, 19, 65) == 0 and lots_for(5000, 0, 65) == 0 and lots_for(5000, 19, 0) == 0


# ---- zone filter ---------------------------------------------------------------------------
def test_bullish_blocks_shorts() -> None:
    assert zone_block_reason(make(direction=Direction.SHORT), Zone.BULLISH) is not None
    assert zone_block_reason(make(direction=Direction.LONG), Zone.BULLISH) is None


def test_bearish_blocks_longs() -> None:
    assert zone_block_reason(make(direction=Direction.LONG), Zone.BEARISH) is not None
    assert zone_block_reason(make(direction=Direction.SHORT), Zone.BEARISH) is None


def test_neutral_allows_both_directions() -> None:
    assert zone_block_reason(make(direction=Direction.LONG, aggressive=True), Zone.NEUTRAL) is None
    assert zone_block_reason(make(direction=Direction.SHORT, aggressive=True), Zone.NEUTRAL) is None


# ---- signal engine -------------------------------------------------------------------------
def engine(cfg: StrategyConfig | None = None, pivots=WIDE) -> SignalEngine:  # type: ignore[no-untyped-def]
    return SignalEngine(cfg or StrategyConfig(), pivots)


def bar(close: float):  # type: ignore[no-untyped-def]
    return candle(at(10, 0), close, close + 1, close - 1, close)


# FAR: R1 200. OR 210-230 → whole above R1 → bullish. Entry 210, R2 250.
LONG_ORB = make(entry=210, stop_level=200, level=200, target_ref="R2", sign="orb")


def test_engine_locks_zone_from_or_not_price() -> None:
    eng = engine(pivots=FAR)
    # OR above R1 → bullish even if we later trade far away.
    first = eng.evaluate(bar(210), [LONG_ORB], 230, 210)
    assert first.zone is Zone.BULLISH
    short = make(direction=Direction.SHORT, entry=250, level=260, stop_level=260,
                 target_ref="S2", sign="short")
    second = eng.evaluate(bar(250), [short], 100, 50)  # OR args ignored once locked
    assert second.zone is Zone.BULLISH
    assert second.accepted == []
    assert second.rejected[0].stage == "zone"


def test_engine_accepts_a_valid_bullish_long() -> None:
    res = engine(pivots=FAR).evaluate(bar(210), [LONG_ORB], 230, 210)
    assert res.zone is Zone.BULLISH and res.rejected == []
    (trade,) = res.accepted
    assert trade.stop.stop_points == 35 and trade.targets.t2 == 250
    assert trade.targets.t1 == 230
    assert trade.risk_budget_inr == 5000


def test_engine_rejects_short_in_bullish_or_zone() -> None:
    short = make(direction=Direction.SHORT, entry=220, level=230, stop_level=230,
                 target_ref="S2", sign="short")
    res = engine(pivots=FAR).evaluate(bar(220), [short], 230, 210)
    assert res.zone is Zone.BULLISH
    assert res.accepted == [] and res.rejected[0].stage == "zone"


def test_engine_rejects_long_in_bearish_or_zone() -> None:
    # FAR S1 100. OR 40-80 wholly below S1.
    long = make(entry=70, stop_level=55, level=55, target_ref="R2", sign="long")
    res = engine(pivots=FAR).evaluate(bar(70), [long], 80, 40)
    assert res.zone is Zone.BEARISH
    assert res.accepted == [] and res.rejected[0].stage == "zone"


def test_engine_neutral_uses_half_of_nearest_1r_level() -> None:
    # GAP: R1 180 S1 20. OR 110-20 inside → neutral. Entry 60 → T2 P 100, T1 80.
    sig = make(
        setup=Setup.FOLLOWUP_CASE_1, entry=60, stop_level=None, stop_on="none",
        aggressive=True, sign="c1", target_ref="ORH",
    )
    res = engine(pivots=GAP).evaluate(bar(60), [sig], 110, 20)
    assert res.zone is Zone.NEUTRAL
    trade = res.accepted[0]
    assert trade.target_zone is Zone.NEUTRAL
    assert trade.targets.t2 == 100 and trade.targets.t2_basis == "P"
    assert trade.targets.t1 == 80 and trade.targets.t1_basis == "50% to P"


def test_engine_option_a_targets_follow_entry_region_not_or_zone() -> None:
    # FAR: R1 200. OR 180-120 straddles → session NEUTRAL; entry 210 > R1 → bullish T2.
    sig = make(entry=210, stop_level=200, level=200, target_ref="R2", sign="orb")
    res = engine(pivots=FAR).evaluate(bar(210), [sig], 180, 120)
    assert res.zone is Zone.NEUTRAL
    (trade,) = res.accepted
    assert trade.target_zone is Zone.BULLISH
    assert trade.targets.t2 == 250 and trade.targets.t2_basis == "R2"
    assert trade.targets.t1 == 230 and trade.targets.t1_basis == "50% to R2"


def test_one_trade_per_sign_id() -> None:
    eng = engine(pivots=FAR)
    assert len(eng.evaluate(bar(210), [LONG_ORB], 230, 210).accepted) == 1
    res = eng.evaluate(bar(211), [LONG_ORB], 230, 210)
    assert res.accepted == [] and res.rejected[0].reason == "sign already traded"


def test_plan_failure_is_reported() -> None:
    # Bullish OR (above R1 120). Entry 175: R2/R3 behind or close; R4 only 5 pts ahead.
    too_close = make(entry=175, stop_level=160, level=160, sign="y")
    res = engine().evaluate(bar(175), [too_close], 150, 130)
    assert res.zone is Zone.BULLISH
    assert res.rejected[0].stage == "plan"


def test_priority_resolves_a_same_candle_conflict() -> None:
    long_orb = make(entry=60, stop_level=40, level=40, target_ref="R2", sign="orb",
                    level_name="ORH")
    short_struct = make(setup=Setup.STRUCTURE_WHIPSAW, direction=Direction.SHORT, entry=100,
                        stop_level=110, stop_on="touch", target_ref="S2", sign="st",
                        level_name="2HH", level=110)
    for order in ([long_orb, short_struct], [short_struct, long_orb]):
        res = engine(pivots=GAP).evaluate(bar(100), order, 110, 95)   # OR inside → neutral
        assert [t.signal.sign_id for t in res.accepted] == ["orb"]
        assert res.rejected[0].stage == "arbiter" and "conflicts" in res.rejected[0].reason


def test_priority_order_among_same_direction_signals() -> None:
    # Entry 60 so neutral T2 (P) clears 1R and half-T1 clears the 10-pt floor.
    a = make(setup=Setup.STRUCTURE_WHIPSAW, entry=60, stop_level=40, stop_on="touch",
             target_ref="R2", sign="st", level_name="2LL", level=40)
    b = make(entry=60, stop_level=40, level=40, target_ref="R2", sign="orb")
    res = engine(pivots=GAP).evaluate(bar(100), [a, b], 110, 95)
    assert [t.signal.sign_id for t in res.accepted] == ["orb", "st"]


def test_opposite_open_position_blocks_unless_allowed() -> None:
    sig = make(entry=60, stop_level=40, level=40, target_ref="R2", sign="orb")
    res = engine(pivots=GAP).evaluate(bar(100), [sig], 110, 95, [Direction.SHORT])
    assert res.accepted == [] and "SHORT position is open" in res.rejected[0].reason
    cfg = StrategyConfig(arbiter=ArbiterConfig(allow_opposite_positions=True))
    res = engine(cfg, pivots=GAP).evaluate(bar(100), [sig], 110, 95, [Direction.SHORT])
    assert len(res.accepted) == 1


def test_maximum_open_positions() -> None:
    sig = make(entry=60, stop_level=40, level=40, target_ref="R2", sign="orb")
    res = engine(pivots=GAP).evaluate(bar(100), [sig], 110, 95, [Direction.LONG] * 5)
    assert "maximum 5 open positions" in res.rejected[0].reason
    res = engine(pivots=GAP).evaluate(bar(100), [sig], 110, 95, [Direction.LONG] * 4)
    assert len(res.accepted) == 1


def test_daily_trade_limits() -> None:
    cfg = StrategyConfig(
        arbiter=ArbiterConfig(max_trades_per_day=2, max_structure_trades_per_day=1)
    )
    eng = engine(cfg, pivots=GAP)

    def structure(n: int) -> SetupSignal:
        return make(setup=Setup.STRUCTURE_WHIPSAW, entry=60, stop_level=40, stop_on="touch",
                    target_ref="R2", sign=f"st{n}", level_name="2LL", level=40)

    assert len(eng.evaluate(bar(100), [structure(1)], None, None).accepted) == 1
    res = eng.evaluate(bar(100), [structure(2)], None, None)
    assert "2LL/3LL/2HH/3HH" in res.rejected[0].reason
    orb = make(entry=60, stop_level=40, level=40, target_ref="R2", sign="orb")
    assert len(eng.evaluate(bar(100), [orb], None, None).accepted) == 1
    third = make(entry=60, stop_level=40, level=40, target_ref="R2", sign="orb2")
    res = eng.evaluate(bar(100), [third], None, None)
    assert "daily limit of 2 trades" in res.rejected[0].reason


def test_without_pivots_the_zone_is_neutral() -> None:
    eng = SignalEngine(StrategyConfig(), None)
    assert eng.zone_for(110, 95) is Zone.NEUTRAL
    # Without pivots only ORH/ORL remain; ORH 140 is ≥1R → T2 ORH, T1 halfway.
    res = eng.evaluate(bar(100), [make(entry=100, stop_level=None, stop_on="none")], 140, 90)
    assert len(res.accepted) == 1
    assert res.accepted[0].targets.t2 == 140
    assert res.accepted[0].targets.t1 == 120
    assert res.accepted[0].targets.t1_basis == "50% to ORH"


def test_arbiter_priority_list_is_complete() -> None:
    names = {s.value for s in Setup}
    assert names == set(ArbiterConfig().priority)
