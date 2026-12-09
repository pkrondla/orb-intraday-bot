"""Ask slip / ask-based option R:R gates and last-entry cutoff."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, time
from pathlib import Path

import pytest

from orb_intraday_bot.core.errors import EntryNotFilledError
from orb_intraday_bot.options.selector import FLAG_DELTA_OUT_OF_BAND
from orb_intraday_bot.risk.engine import RiskEngine
from orb_intraday_bot.risk.entry_quality import (
    ask_option_rr,
    ask_slip_points,
    entry_quality_denial,
)
from orb_intraday_bot.risk.limits import RiskLimits
from tests.execution_support import make_rig
from tests.runtime_support import at
from tests.unit.test_live_runner_execution import Session
from tests.unit.test_paper import OPENED, make_trade


def test_ask_option_rr_matches_card_math() -> None:
    # Plan SL/T1 frozen; ask above plan entry → R:R collapses below 1.
    assert ask_slip_points(197.45, 193.21) == pytest.approx(4.24)
    rr = ask_option_rr(197.45, 176.06, 214.65)
    assert rr == pytest.approx((214.65 - 197.45) / (197.45 - 176.06))
    assert rr < 1.0


def test_entry_quality_denial_reasons() -> None:
    assert entry_quality_denial(
        ask=197.45, plan_entry=193.21, plan_sl=176.06, plan_t1=214.65,
        max_slip_points=3.0, min_rr=1.0, delta_out_of_band=False,
        reject_delta_out_of_band=True,
    ) == "ask slip 4.24 pts (max 3)"
    denied = entry_quality_denial(
        ask=197.45, plan_entry=193.21, plan_sl=176.06, plan_t1=214.65,
        max_slip_points=5.0, min_rr=1.0, delta_out_of_band=False,
        reject_delta_out_of_band=True,
    )
    assert denied is not None and denied.startswith("ask option R:R")
    assert entry_quality_denial(
        ask=150.2, plan_entry=150.0, plan_sl=130.75, plan_t1=205.0,
        max_slip_points=3.0, min_rr=1.0, delta_out_of_band=True,
        reject_delta_out_of_band=True,
    ) == "delta out of band"
    assert entry_quality_denial(
        ask=150.2, plan_entry=150.0, plan_sl=130.75, plan_t1=205.0,
        max_slip_points=3.0, min_rr=1.0, delta_out_of_band=False,
        reject_delta_out_of_band=True,
    ) is None


def test_risk_engine_rejects_ask_slip_and_rr() -> None:
    eng = RiskEngine(limits=RiskLimits(
        max_entry_slip_option_points=3.0,
        min_ask_option_rr=1.0,
        reject_delta_out_of_band=True,
    ))
    eng.reset_day(date(2026, 10, 16))
    denied = eng.check_entry(lots=1, ask_slip_points=4.0)
    assert not denied.allowed and "ask slip" in denied.reason
    assert not eng.check_entry(lots=1, ask_option_rr=0.79).allowed
    assert not eng.check_entry(lots=1, ask_option_rr_missing=True).allowed
    assert not eng.check_entry(lots=1, delta_out_of_band=True).allowed
    assert eng.check_entry(lots=1, ask_slip_points=1.0, ask_option_rr=1.25).allowed


def test_executor_vetoes_large_ask_slip(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.limits.max_entry_slip_option_points = 0.05
    trade, plan = make_trade()
    rig.quotes.set(149.9, 150.2)
    with pytest.raises(EntryNotFilledError, match="ask slip"):
        rig.executor.enter(trade, plan, OPENED)


def test_executor_vetoes_delta_out_of_band(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, limits=RiskLimits(reject_delta_out_of_band=True))
    trade, plan = make_trade()
    plan = replace(plan, flags=(FLAG_DELTA_OUT_OF_BAND,))
    with pytest.raises(EntryNotFilledError, match="delta out of band"):
        rig.executor.enter(trade, plan, OPENED)


def test_lenient_defaults_allow_near_1_rr_and_out_of_band_delta() -> None:
    eng = RiskEngine(limits=RiskLimits())
    eng.reset_day(date(2026, 10, 16))
    assert eng.check_entry(lots=1, ask_slip_points=4.5, ask_option_rr=0.78).allowed
    assert eng.check_entry(lots=1, delta_out_of_band=True, ask_option_rr=1.1).allowed


def test_last_entry_cutoff_blocks_new_entries(tmp_path: Path) -> None:
    s = Session(tmp_path, at(14, 40), square_off_at=time(15, 20))
    runner = s.runner(
        last_entry_at=time(14, 45),
        last_entry_expiry_at=time(14, 15),
    )
    runner._option_expiry_session = False
    assert not runner._past_last_entry()
    s.h.clock.set(at(14, 45))
    assert runner._past_last_entry()

    s.h.clock.set(at(14, 10))
    runner._option_expiry_session = True
    assert not runner._past_last_entry()
    s.h.clock.set(at(14, 15))
    assert runner._past_last_entry()
