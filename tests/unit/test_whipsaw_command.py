"""/whipsaw: enable or disable structure whipsaw only from Telegram."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from orb_intraday_bot.app.context import AppContext
from orb_intraday_bot.app.serve import ServeState, handle_command
from orb_intraday_bot.config.settings import StrategyConfig
from orb_intraday_bot.core.clock import IST
from orb_intraday_bot.risk.engine import RiskEngine
from orb_intraday_bot.risk.limits import RiskLimits
from orb_intraday_bot.runtime.alerts import Alerts
from orb_intraday_bot.runtime.setup_overrides import OVERRIDE_FILE_NAME, SetupControls
from orb_intraday_bot.runtime.telegram_commands import CommandBus, CommandKind, parse_command
from tests.runtime_support import Recorder
from tests.unit.test_serve_execution import _settings

NOW = datetime(2026, 10, 16, 10, 0, tzinfo=IST)


def _fresh(tmp_path: Path) -> tuple[AppContext, ServeState]:
    cfg = StrategyConfig()
    ctx = AppContext(_settings(data_dir=tmp_path), cfg, tmp_path)
    risk = RiskEngine(limits=RiskLimits(), capital_inr=cfg.sizing.capital_inr)
    risk.reset_day(date(2026, 10, 16))
    state = ServeState(bus=CommandBus(), risk=risk)
    state.setups = SetupControls(cfg, tmp_path)
    return ctx, state


def _send(arg: str, *, ctx: AppContext, state: ServeState) -> list[str]:
    replies: list[str] = []
    handle_command(
        parse_command(f"/whipsaw {arg}".rstrip() if arg else "/whipsaw"),
        ctx=ctx,
        alerts=Alerts(Recorder()),
        state=state,
        reply=replies.append,
        now=NOW,
    )
    return replies


def test_whipsaw_command_is_parsed() -> None:
    assert parse_command("/whipsaw off").kind is CommandKind.WHIPSAW
    assert parse_command("/whipsaw off").arg == "off"


def test_setup_labels_distinguish_structure_and_additional() -> None:
    from orb_intraday_bot.core.labels import format_pattern_kind, format_setup_name
    from orb_intraday_bot.core.signals import PatternKind, Setup

    assert "structure" in format_setup_name(Setup.STRUCTURE_WHIPSAW)
    assert "additional" in format_setup_name(Setup.ADDITIONAL_WHIPSAW)
    assert "2LL" in format_setup_name(Setup.STRUCTURE_WHIPSAW)
    assert "follow-up" in format_setup_name(Setup.ADDITIONAL_WHIPSAW).lower()
    assert "additional" in format_pattern_kind(PatternKind.WHIPSAW_CANCELLED)
    assert format_setup_name(Setup.ORB_BREAKOUT) == "ORB_BREAKOUT"


def test_whipsaw_off_disables_structure_only_and_persists(tmp_path: Path) -> None:
    ctx, state = _fresh(tmp_path)
    assert ctx.cfg.enabled_setups.whipsaw_structure is True
    out = _send("off", ctx=ctx, state=state)
    assert ctx.cfg.enabled_setups.whipsaw_structure is False
    assert ctx.cfg.enabled_setups.additional_whipsaw is True
    assert "disabled" in out[0].lower()
    assert "Additional whipsaw" in out[0]
    assert (tmp_path / OVERRIDE_FILE_NAME).exists()

    again = SetupControls(StrategyConfig(), tmp_path)
    assert again.load_saved() == []
    assert again.get() is False


def test_whipsaw_reset_restores_structure(tmp_path: Path) -> None:
    ctx, state = _fresh(tmp_path)
    _send("off", ctx=ctx, state=state)
    _send("reset", ctx=ctx, state=state)
    assert ctx.cfg.enabled_setups.whipsaw_structure is True
    assert not (tmp_path / OVERRIDE_FILE_NAME).exists()


def test_whipsaw_status_is_structure_only(tmp_path: Path) -> None:
    ctx, state = _fresh(tmp_path)
    out = _send("", ctx=ctx, state=state)[0]
    assert "Structure whipsaw" in out
    assert "Additional whipsaw" in out  # clarification that it is not controlled
    assert "on|off|reset" in out
