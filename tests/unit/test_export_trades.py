"""The analysis CSV: one row per signal, the trade when one was opened, and /export."""

from __future__ import annotations

import csv
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr

from orb_intraday_bot import cli
from orb_intraday_bot.app.context import AppContext
from orb_intraday_bot.app.export_trades import (
    COLUMNS,
    ExportBounds,
    build_trade_export,
    parse_export_bounds,
)
from orb_intraday_bot.app.serve import ServeState, handle_command
from orb_intraday_bot.config.settings import Settings, StrategyConfig
from orb_intraday_bot.core.clock import IST
from orb_intraday_bot.core.models import Direction
from orb_intraday_bot.core.signals import Setup, SetupSignal
from orb_intraday_bot.execution.models import OrderIntent, OrderLeg, OrderRecord, OrderStatus
from orb_intraday_bot.paper.models import ExitReason, Fill, Position, PositionStatus
from orb_intraday_bot.risk.engine import RiskEngine
from orb_intraday_bot.runtime.alerts import Alerts
from orb_intraday_bot.runtime.telegram_commands import Command, CommandBus, CommandKind
from orb_intraday_bot.storage.store import TradeStore
from tests.runtime_support import CFG, Recorder, make_day, real_day


def _signal(
    when: datetime, *, setup: Setup = Setup.ORB_BREAKOUT, sign_id: str = "sign-1", note: str = ""
) -> SetupSignal:
    return SetupSignal(
        setup=setup,
        direction=Direction.LONG,
        level_name="ORH",
        level_value=25010.0,
        candle_start=when,
        entry_price=25005.0,
        entry_basis="close",
        sign_id=sign_id,
        stop_level=24970.0,
        stop_on="touch",
        target_ref="R1",
        note=note,
    )


def _closed(signal_id: str, opened: datetime, closed_at: datetime) -> Position:
    fill = Fill(
        time=closed_at,
        reason=ExitReason.T1,
        lots=1,
        quantity=75,
        futures_price=25050.0,
        option_price=120.0,
        price_source="live",
        option_gross=1500.0,
        futures_points=50.0,
        charges=30.0,
    )
    return Position(
        position_id=signal_id,
        setup="ORB_BREAKOUT",
        direction=Direction.LONG,
        level_name="ORH",
        sign_id="sign-1",
        zone="NEUTRAL",
        opened_at=opened,
        trading_symbol="NIFTY26OCT25000CE",
        kind="CE",
        strike=25000,
        expiry="2026-10-27",
        lot_size=75,
        tick_size=0.05,
        delta_used=0.55,
        entry_ltp=100.0,
        entry_charges=20.0,
        futures_entry=25000.0,
        hard_stop=24965.0,
        close_exit_level=24980.0,
        t1=25050.0,
        t2=25100.0,
        t1_trigger=25048.0,
        sl_exit=80.0,
        t1_option=120.0,
        t2_option=140.0,
        lots=1,
        t1_book_lots=1,
        remaining_lots=0,
        status=PositionStatus.CLOSED,
        closed_at=closed_at,
        fills=[fill],
        notes=["entry: retest", "stop: 35 points", "T1: pivot R1", "T2: none"],
        flags=["trend"],
        order_mode="dry_run",
        planned_entry=98.0,
        strategy_hash="abc123",
        entry_order_id="ord-1",
        stop_order_id="stop-9",
        stop_trigger=80.0,
        r_ladder=True,
        r_ladder_arm=1,
        t1_done=True,
        reward_rung_sent=1.0,
    )


def _store() -> TradeStore:
    opened = datetime(2026, 10, 15, 9, 36, tzinfo=IST)
    closed_at = datetime(2026, 10, 15, 10, 42, tzinfo=IST)
    taken = _signal(opened, note="swing broken")
    rejected = _signal(
        datetime(2026, 10, 15, 9, 27, tzinfo=IST),
        setup=Setup.PIVOT_BREAKOUT,
        sign_id="sign-2",
        note="no target",
    )
    later = _signal(datetime(2026, 10, 16, 10, 0, tzinfo=IST), sign_id="sign-3")
    store = TradeStore(":memory:")
    store.record_signal(rejected, "rejected", "zone", "neutral zone has no target")
    store.record_signal(taken, "accepted")
    store.record_signal(later, "rejected", "risk", "daily loss")
    position = _closed(taken.signal_id, opened, closed_at)
    store.save_position(position, closed_at)
    store.save_position(
        Position(
            position_id="orphan",
            setup="FAKE_BREAK",
            direction=Direction.SHORT,
            level_name="ORL",
            sign_id="sign-9",
            zone="BEAR",
            opened_at=datetime(2026, 10, 15, 11, 0, tzinfo=IST),
            trading_symbol="NIFTY26OCT25000PE",
            kind="PE",
            strike=25000,
            expiry="2026-10-27",
            lot_size=75,
            tick_size=0.05,
            delta_used=0.5,
            entry_ltp=90.0,
            entry_charges=10.0,
            futures_entry=24900.0,
            hard_stop=24935.0,
            close_exit_level=None,
            t1=24850.0,
            t2=24850.0,
            sl_exit=70.0,
            t1_option=110.0,
            t2_option=110.0,
            lots=1,
            t1_book_lots=1,
            remaining_lots=1,
        ),
        datetime(2026, 10, 15, 11, 0, tzinfo=IST),
    )
    store.save_order(
        OrderRecord(
            OrderIntent(taken.signal_id, OrderLeg.ENTRY, "NIFTY26OCT25000CE", "BUY", 75, "MARKET"),
            status=OrderStatus.FILLED,
            filled_qty=75,
            avg_price=100.0,
            mode="dry_run",
            created_at=opened,
            updated_at=opened,
        )
    )
    return store


def _rows(text: str) -> list[dict[str, str]]:
    data = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    return list(csv.DictReader(data.splitlines()))


def test_export_defines_itself_and_keeps_rejects_next_to_trades() -> None:
    store = _store()
    export = build_trade_export(store)
    assert export.csv_text.startswith("# ORB intraday bot trade export.")
    assert "counted_in_performance=yes only for a closed trade" in export.csv_text
    assert "Do not treat modeled rupees as broker fills." in export.csv_text
    assert "HARD_STOP" in export.csv_text and "FAKE_BREAK" in export.csv_text
    assert export.filename == "orb-trades-2026-10-15-to-2026-10-16.csv"
    assert export.signals == 4 and export.taken == 2 and export.closed_trades == 1

    rows = _rows(export.csv_text)
    assert list(rows[0]) == list(COLUMNS)
    rejected, taken, orphan, later = rows

    assert rejected["taken"] == "no"
    assert rejected["signal_status"] == "rejected"
    assert rejected["reject_stage"] == "zone"
    assert rejected["reject_reason"] == "neutral zone has no target"
    assert rejected["signal_note"] == "no target"
    assert rejected["net_option_pnl_inr"] == ""
    assert rejected["counted_in_performance"] == "no"

    assert taken["taken"] == "yes"
    assert taken["signal_status"] == "accepted"
    assert taken["signal_futures_entry"] == "25005.00"
    assert taken["futures_entry"] == "25000.00"
    assert taken["zone"] == "NEUTRAL"
    assert taken["entry_basis"] == "retest"
    assert taken["stop_basis"] == "35 points"
    assert taken["t1_basis"] == "pivot R1"
    assert taken["flags"] == "trend"
    assert taken["initial_risk_points"] == "35.00"
    assert taken["t1_distance_points"] == "50.00"
    assert taken["t1_r"] == "1.43"
    assert taken["t1_trigger"] == "25048.00"
    assert taken["t2_trigger"] == ""
    assert taken["option_symbol"] == "NIFTY26OCT25000CE"
    assert taken["option_right"] == "CE"
    assert taken["quantity"] == "75"
    assert taken["entry_premium_minus_planned"] == "2.00"
    assert taken["order_mode"] == "dry_run"
    assert taken["strategy_hash"] == "abc123"
    assert taken["r_ladder_arm"] == "1"
    assert taken["minutes_held"] == "66.0"
    assert taken["futures_points_lot_weighted"] == "50.00"
    assert taken["r_multiple"] == "1.43"
    assert taken["gross_option_pnl_inr"] == "1500.00"
    assert taken["exit_charges_inr"] == "30.00"
    assert taken["total_charges_inr"] == "50.00"
    assert taken["net_option_pnl_inr"] == "1450.00"
    assert taken["win"] == "yes"
    assert taken["counted_in_performance"] == "yes"
    assert taken["fill_price_sources"] == "live"
    assert taken["closed"] == "yes"
    assert "10:42 T1 lots=1 qty=75" in taken["exits"]
    assert "source=live" in taken["exits"]
    assert taken["orders"] == "ENTRY FILLED qty=75 avg=100.00"
    assert taken["entry_order_id"] == "ord-1"
    assert taken["stop_trigger"] == "80.00"

    assert orphan["signal_id"] == "orphan"
    assert orphan["taken"] == "yes"
    assert orphan["signal_status"] == ""
    assert orphan["closed"] == "no"
    assert orphan["net_option_pnl_inr"] == ""
    assert orphan["counted_in_performance"] == "no"
    assert orphan["setup"] == "FAKE_BREAK"

    assert later["trade_date"] == "2026-10-16"
    assert later["reject_reason"] == "daily loss"

    one_day = build_trade_export(store, date(2026, 10, 16), date(2026, 10, 16))
    assert one_day.signals == 1
    assert one_day.filename == "orb-trades-2026-10-16.csv"
    assert "2 closed" not in one_day.caption
    assert "1 signal(s), 0 taken, 0 closed" in one_day.caption


def _bounds(arg: str, today: date) -> ExportBounds:
    parsed = parse_export_bounds(arg, today)
    assert isinstance(parsed, ExportBounds)
    return parsed


def test_parse_export_bounds() -> None:
    today = date(2026, 10, 15)
    assert _bounds("", today).first is None
    assert _bounds("week", today).first == date(2026, 10, 9)
    assert _bounds("month", today).first == date(2026, 10, 1)
    day = _bounds("2026-10-15", today)
    assert day.first == day.last == today
    both = _bounds("2026-10-01 2026-10-15", today)
    assert (both.first, both.last) == (date(2026, 10, 1), today)
    assert "Usage" in str(parse_export_bounds("yesterday", today))
    assert "start date is after" in str(parse_export_bounds("2026-10-20 2026-10-01", today))


def test_export_command_sends_the_file_and_explains_a_bad_range(tmp_path: Path) -> None:
    ctx = AppContext(
        Settings.model_construct(
            data_dir=tmp_path,
            telegram_bot_token=SecretStr(""),
            telegram_chat_id="",
            live_mode="paper",
            live_armed=False,
            strategy_config_path=Path("config/default.yaml"),
        ),
        StrategyConfig(),
        tmp_path,
    )
    now = datetime(2026, 10, 15, 16, tzinfo=IST)
    state = ServeState(bus=CommandBus(), risk=RiskEngine())
    replies: list[str] = []
    handle_command(
        Command(CommandKind.EXPORT, "nope"),
        ctx=ctx, alerts=Alerts(Recorder()), state=state, reply=replies.append, now=now,
    )
    assert replies == [
        "Usage: /export [day|week|month|YYYY-MM-DD|YYYY-MM-DD YYYY-MM-DD]\n"
        "No argument exports every recorded signal and trade."
    ]

    replies.clear()
    handle_command(
        Command(CommandKind.EXPORT),
        ctx=ctx, alerts=Alerts(Recorder()), state=state, reply=replies.append, now=now,
    )
    assert replies == ["No database yet."]

    store = TradeStore(ctx.database_path)
    taken = _signal(datetime(2026, 10, 15, 9, 36, tzinfo=IST))
    store.record_signal(taken, "accepted")
    store.save_position(
        _closed(taken.signal_id, taken.candle_start, datetime(2026, 10, 15, 10, 42, tzinfo=IST)),
        datetime(2026, 10, 15, 10, 42, tzinfo=IST),
    )
    store.close()

    class _Files:
        def __init__(self) -> None:
            self.docs: list[tuple[str, bytes, str]] = []

        def send(self, text: str) -> bool:
            return True

        def send_document(self, filename: str, content: bytes, caption: str) -> bool:
            self.docs.append((filename, content, caption))
            return True

    files = _Files()
    replies.clear()
    handle_command(
        Command(CommandKind.EXPORT, "week"),
        ctx=ctx, alerts=Alerts(files), state=state, reply=replies.append, now=now,
    )
    assert replies == []
    name, content, caption = files.docs[0]
    assert name == "orb-trades-2026-10-15.csv"
    assert content.startswith(b"# ORB intraday bot trade export.")
    assert b"counted_in_performance" in content
    assert "1 closed" in caption

    replies.clear()
    handle_command(
        Command(CommandKind.EXPORT),
        ctx=ctx, alerts=Alerts(Recorder()), state=state, reply=replies.append, now=now,
    )
    assert "could not be sent" in replies[0]
    assert "orb-bot export --csv trades.csv" in replies[0]


def test_cli_export_writes_the_csv_and_rejects_a_bad_date(
    tmp_path: Path,
    cli_context: Callable[..., object],
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli_context()
    assert cli.main(["export", "--csv", str(tmp_path / "missing.csv")]) == 1
    assert "No database" in capsys.readouterr().out

    store = TradeStore(tmp_path / CFG.paper.database_file)
    day = make_day(store)
    for candle in real_day():
        day.on_candle(candle)
    day.paper.close_all(datetime(2026, 10, 15, 10, 3, tzinfo=IST), 22890.0)
    store.close()

    out = tmp_path / "trades.csv"
    code = cli.main(
        ["export", "--from", "2026-10-15", "--to", "2026-10-15", "--csv", str(out)]
    )
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# ORB intraday bot trade export.")
    assert any(line.startswith("trade_date,") for line in text.splitlines())
    printed = capsys.readouterr().out
    assert "Written to" in printed and "closed" in printed

    assert cli.main(["export", "--from", "2026-10-15", "--to", "2026-10-15"]) == 0
    streamed = capsys.readouterr()
    assert streamed.out.startswith("# ORB intraday bot trade export.")
    assert "closed" in streamed.err

    assert cli.main(["export", "--from", "15-10-2026"]) == 1
    assert "YYYY-MM-DD" in capsys.readouterr().out
    assert cli.main(["export", "--from", "2026-10-20", "--to", "2026-10-01"]) == 1
