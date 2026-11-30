"""One CSV of every signal the bot recorded, with the trade when one was opened.

The file is meant to be handed to an analyst, including an LLM, without the codebase.
Definitions live in the `#` lines at the top. Summary P&L is filled in only for a closed
trade, so a sum of `net_option_pnl_inr` is the bot's closed result.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from orb_intraday_bot.core.clock import IST
from orb_intraday_bot.paper.models import Position
from orb_intraday_bot.storage.store import TradeStore

COLUMNS: tuple[str, ...] = (
    "trade_date",
    "signal_time_ist",
    "signal_id",
    "sign_id",
    "setup",
    "direction",
    "level_name",
    "level_value",
    "signal_futures_entry",
    "signal_note",
    "signal_status",
    "reject_stage",
    "reject_reason",
    "taken",
    "strategy_hash",
    "zone",
    "entry_basis",
    "stop_basis",
    "t1_basis",
    "t2_basis",
    "flags",
    "futures_entry",
    "hard_stop",
    "initial_risk_points",
    "close_exit_level",
    "t1",
    "t1_trigger",
    "t2",
    "t2_trigger",
    "t1_distance_points",
    "t1_r",
    "option_symbol",
    "option_right",
    "strike",
    "expiry",
    "lots",
    "lot_size",
    "quantity",
    "t1_book_lots",
    "delta_used",
    "planned_option_premium",
    "entry_option_premium",
    "entry_premium_minus_planned",
    "entry_charges_inr",
    "sl_exit_option",
    "crash_net_option",
    "t1_option",
    "t2_option",
    "r_ladder_on",
    "r_ladder_arm",
    "breakeven_after_t1",
    "stop_at_entry",
    "option_ladder_stop",
    "reward_rung_sent",
    "opened_at_ist",
    "closed_at_ist",
    "minutes_held",
    "closed",
    "t1_reached",
    "futures_points_lot_weighted",
    "r_multiple",
    "gross_option_pnl_inr",
    "exit_charges_inr",
    "total_charges_inr",
    "net_option_pnl_inr",
    "win",
    "counted_in_performance",
    "order_mode",
    "fill_price_sources",
    "exits",
    "entry_order_id",
    "stop_order_id",
    "stop_trigger",
    "orders",
)

_PREAMBLE: tuple[str, ...] = (
    "# ORB intraday bot trade export. One row per signal the bot recorded.",
    "# Give this file to an analyst as it is. The definitions below are the bot's.",
    "# Times are Asia/Kolkata. The session is 3-minute candles.",
    "# taken=yes means a position was opened. signal_status is accepted, rejected, or released.",
    "# A released signal was accepted and then not entered (the option plan failed, or the "
    "entry order did not fill).",
    "# counted_in_performance=yes only for a closed trade. Sum net_option_pnl_inr over those "
    "rows only.",
    "# Open trades and signals that were not taken are context. Their P&L columns are blank.",
    "# Partial exits on a trade that is still open are in the exits column and are not in "
    "the P&L columns.",
    "# win=yes when net_option_pnl_inr > 0. Charges are already subtracted. Blank when the "
    "trade is not closed.",
    "# futures_points_lot_weighted is the signed futures move, averaged by the lots closed. "
    "It ignores charges.",
    "# r_multiple is futures_points_lot_weighted divided by initial_risk_points.",
    "# initial_risk_points is the distance from the futures entry to the hard stop.",
    "# t1_distance_points is the distance from the futures entry to T1, in the trade's favour.",
    "# t1_r is t1_distance_points divided by initial_risk_points.",
    "# t1_trigger and t2_trigger are blank when the chart level itself is the trigger.",
    "# entry_premium_minus_planned is the filled option premium minus the premium the plan "
    "used. Blank when the plan premium was not stored.",
    "# order_mode is paper (simulated), dry_run (live quotes, no broker order), or live "
    "(a real order).",
    "# fill_price_sources: live is a real option price, modeled is derived from the futures "
    "price, mixed is both. Do not treat modeled rupees as broker fills.",
    "# crash_net_option of 0 means the broker stop used sl_exit_option.",
    "# stop_trigger is blank when no protective stop price was stored.",
    "# strategy_hash identifies the rule set on a taken trade. It is not the rule text. "
    "Rejected signals do not store it.",
    "# One sign_id can produce several signals. At most one of them is taken.",
    "# exits lists each fill as HH:MM REASON lots= qty= fut= opt= source= gross_inr= "
    "points= charges_inr=, separated by ' | '.",
    "# orders lists each broker or dry-run order as LEG STATUS qty= avg= trg=, "
    "separated by ' | '.",
    "# Exit reasons: HARD_STOP futures stop; BREAKEVEN_STOP stop moved to entry; "
    "R_LADDER option stop trailed; CLOSE_STOP candle closed back through the level; "
    "ORB_REVERSE the opposite opening-range breakout replaced the fade; "
    "OPTION_STOP option price hit its stop; T1 first target; T2 runner; EOD end of day; "
    "SQUARE_OFF square-off time; FLATTEN operator or kill switch; "
    "MANUAL operator closed this position; BROKER_STOP the broker protective stop filled.",
    "# Setups: ORB_BREAKOUT opening-range breakout; PIVOT_BREAKOUT a pivot traded as an "
    "opening-range level; TRAP_REVERSE_RETEST bull or bear trap; "
    "FOLLOWUP_CASE_1 fade before the breakout confirmed; "
    "FOLLOWUP_CASE_2 fade after it confirmed; "
    "ADDITIONAL_WHIPSAW continuation after repeated rejections; "
    "CONSOLIDATION_BREAKOUT break of a consolidation; "
    "STRUCTURE_WHIPSAW 2LL/3LL or 2HH/3HH; FAKE_BREAK fake breakdown or breakout.",
    "# The database does not store opening-range width, the pivot ladder, the price path, "
    "maximum favourable or adverse excursion, or the capital and risk percent in force "
    "at entry. reward_rung_sent is the last profit alert, not the best price reached.",
)

EXPORT_USAGE = (
    "Usage: /export [day|week|month|YYYY-MM-DD|YYYY-MM-DD YYYY-MM-DD]\n"
    "No argument exports every recorded signal and trade."
)


@dataclass(frozen=True, slots=True)
class ExportBounds:
    first: date | None
    last: date | None


@dataclass(frozen=True, slots=True)
class TradeExport:
    csv_text: str
    filename: str
    caption: str
    signals: int
    taken: int
    closed_trades: int


def parse_export_bounds(arg: str, today: date) -> ExportBounds | str:
    """Turn a Telegram argument into an inclusive date range. A string is the usage error."""
    text = " ".join((arg or "").split())
    if not text or text.lower() == "all":
        return ExportBounds(None, None)
    word = text.lower()
    if word in {"day", "today", "d"}:
        return ExportBounds(today, today)
    if word in {"week", "w"}:
        return ExportBounds(today - timedelta(days=6), today)
    if word in {"month", "m"}:
        return ExportBounds(today.replace(day=1), today)
    parts = text.split()
    try:
        if len(parts) == 1:
            day = date.fromisoformat(parts[0])
            return ExportBounds(day, day)
        if len(parts) == 2:
            first, last = date.fromisoformat(parts[0]), date.fromisoformat(parts[1])
        else:
            return EXPORT_USAGE
    except ValueError:
        return EXPORT_USAGE
    if first > last:
        return "The start date is after the end date.\n" + EXPORT_USAGE
    return ExportBounds(first, last)


def build_trade_export(
    store: TradeStore, first: date | None = None, last: date | None = None
) -> TradeExport:
    """Every signal in the range, with its position and orders when they exist."""
    days = [d for d in store.trade_days() if _in_range(d, first, last)]
    positions: dict[str, Position] = {}
    signal_rows: list[sqlite3.Row] = []
    orders: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for day in days:
        signal_rows.extend(store.signals_for_day(day))
        for position in store.positions_for_day(day):
            positions[position.position_id] = position
        for order in store.orders_for_day(day):
            orders[str(order["signal_id"])].append(order)

    seen: set[str] = set()
    indexed: list[tuple[date, str, str, dict[str, str]]] = []
    for row in signal_rows:
        signal_id = str(row["signal_id"])
        seen.add(signal_id)
        built = _row(row, positions.get(signal_id), orders.get(signal_id, []))
        indexed.append((_row_date(built), built["signal_time_ist"], signal_id, built))
    for position in positions.values():
        if position.position_id in seen:
            continue
        built = _row(None, position, orders.get(position.position_id, []))
        indexed.append(
            (_row_date(built), built["signal_time_ist"], position.position_id, built)
        )
    indexed.sort(key=lambda item: (item[0], item[1], item[2]))
    records = [item[3] for item in indexed]
    closed = sum(1 for record in records if record["counted_in_performance"] == "yes")
    taken = sum(1 for record in records if record["taken"] == "yes")
    row_dates = [item[0] for item in indexed]
    return TradeExport(
        csv_text=_render(records),
        filename=_filename(row_dates),
        caption=_caption(len(records), taken, closed, row_dates, first, last),
        signals=len(records),
        taken=taken,
        closed_trades=closed,
    )


def _render(records: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    buf.write("\n".join(_PREAMBLE))
    buf.write("\n")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(COLUMNS)
    for record in records:
        writer.writerow([record[name] for name in COLUMNS])
    return buf.getvalue()


def _row(
    signal: sqlite3.Row | None,
    position: Position | None,
    order_rows: list[sqlite3.Row],
) -> dict[str, str]:
    out = dict.fromkeys(COLUMNS, "")
    if signal is not None:
        _fill_signal(out, signal)
    elif position is not None:
        opened = _as_ist(position.opened_at)
        out["trade_date"] = opened.date().isoformat()
        out["signal_time_ist"] = f"{opened:%H:%M}"
        out["signal_id"] = position.position_id
        out["sign_id"] = position.sign_id
        out["setup"] = position.setup
        out["direction"] = position.direction.value
        out["level_name"] = position.level_name
    if position is not None:
        _fill_position(out, position)
    out["orders"] = _orders_text(order_rows)
    return out


def _fill_signal(out: dict[str, str], signal: sqlite3.Row) -> None:
    candle = str(signal["candle_start"])
    out["trade_date"] = str(signal["trade_date"])
    out["signal_time_ist"] = candle[11:16] if len(candle) >= 16 else ""
    out["signal_id"] = str(signal["signal_id"])
    out["sign_id"] = str(signal["sign_id"])
    out["setup"] = str(signal["setup"])
    out["direction"] = str(signal["direction"])
    out["level_name"] = str(signal["level_name"])
    out["level_value"] = _num(float(signal["level_value"]), 2)
    out["signal_futures_entry"] = _num(float(signal["entry_price"]), 2)
    out["signal_note"] = str(signal["note"] or "")
    out["signal_status"] = str(signal["status"])
    out["reject_stage"] = str(signal["stage"] or "")
    out["reject_reason"] = str(signal["reason"] or "")
    out["taken"] = "no"
    out["counted_in_performance"] = "no"


def _fill_position(out: dict[str, str], position: Position) -> None:
    opened = _as_ist(position.opened_at)
    risk = abs(position.futures_entry - position.hard_stop)
    t1_distance = position.sign * (position.t1 - position.futures_entry)
    out["taken"] = "yes"
    out["strategy_hash"] = position.strategy_hash
    out["zone"] = position.zone
    out["entry_basis"] = _basis(position.notes, "entry")
    out["stop_basis"] = _basis(position.notes, "stop")
    out["t1_basis"] = _basis(position.notes, "T1")
    out["t2_basis"] = _basis(position.notes, "T2")
    out["flags"] = "|".join(position.flags)
    out["futures_entry"] = _num(position.futures_entry, 2)
    out["hard_stop"] = _num(position.hard_stop, 2)
    out["initial_risk_points"] = _num(risk, 2)
    if position.close_exit_level is not None:
        out["close_exit_level"] = _num(position.close_exit_level, 2)
    out["t1"] = _num(position.t1, 2)
    if position.t1_trigger is not None:
        out["t1_trigger"] = _num(position.t1_trigger, 2)
    out["t2"] = _num(position.t2, 2)
    if position.t2_trigger is not None:
        out["t2_trigger"] = _num(position.t2_trigger, 2)
    out["t1_distance_points"] = _num(t1_distance, 2)
    if risk:
        out["t1_r"] = _num(t1_distance / risk, 2)
    out["option_symbol"] = position.trading_symbol
    out["option_right"] = position.kind
    out["strike"] = str(position.strike)
    out["expiry"] = position.expiry
    out["lots"] = str(position.lots)
    out["lot_size"] = str(position.lot_size)
    out["quantity"] = str(position.quantity)
    out["t1_book_lots"] = str(position.t1_book_lots)
    out["delta_used"] = _num(position.delta_used, 4)
    if position.planned_entry > 0:
        out["planned_option_premium"] = _num(position.planned_entry, 2)
        out["entry_premium_minus_planned"] = _num(
            position.entry_ltp - position.planned_entry, 2
        )
    out["entry_option_premium"] = _num(position.entry_ltp, 2)
    out["entry_charges_inr"] = _num(position.entry_charges, 2)
    out["sl_exit_option"] = _num(position.sl_exit, 2)
    out["crash_net_option"] = _num(position.crash_net, 2)
    out["t1_option"] = _num(position.t1_option, 2)
    out["t2_option"] = _num(position.t2_option, 2)
    out["r_ladder_on"] = _yes(position.r_ladder)
    out["r_ladder_arm"] = str(position.r_ladder_arm)
    out["breakeven_after_t1"] = _yes(position.breakeven_after_t1)
    out["stop_at_entry"] = _yes(position.stop_at_entry)
    out["option_ladder_stop"] = _num(position.option_ladder_stop, 2)
    out["reward_rung_sent"] = _num(position.reward_rung_sent, 2)
    out["opened_at_ist"] = _stamp(opened)
    out["closed"] = _yes(not position.is_open)
    out["t1_reached"] = _yes(position.t1_done)
    out["order_mode"] = position.order_mode
    out["fill_price_sources"] = _sources(position)
    out["exits"] = _exits(position)
    out["entry_order_id"] = position.entry_order_id
    out["stop_order_id"] = position.stop_order_id
    if position.stop_trigger > 0:
        out["stop_trigger"] = _num(position.stop_trigger, 2)
    out["counted_in_performance"] = "no"
    if position.is_open or position.closed_at is None:
        return
    closed = _as_ist(position.closed_at)
    held = (closed - opened).total_seconds() / 60
    out["closed_at_ist"] = _stamp(closed)
    out["minutes_held"] = _num(held, 1)
    out["futures_points_lot_weighted"] = _num(position.futures_points, 2)
    if risk:
        out["r_multiple"] = _num(position.futures_points / risk, 2)
    out["gross_option_pnl_inr"] = _num(position.gross_option_pnl, 2)
    out["exit_charges_inr"] = _num(position.total_charges - position.entry_charges, 2)
    out["total_charges_inr"] = _num(position.total_charges, 2)
    out["net_option_pnl_inr"] = _num(position.net_option_pnl, 2)
    out["win"] = _yes(position.net_option_pnl > 0)
    out["counted_in_performance"] = "yes"


def _exits(position: Position) -> str:
    parts: list[str] = []
    for fill in position.fills:
        when = _as_ist(fill.time)
        parts.append(
            f"{when:%H:%M} {fill.reason.value} lots={fill.lots} qty={fill.quantity} "
            f"fut={fill.futures_price:.2f} opt={fill.option_price:.2f} "
            f"source={fill.price_source} gross_inr={fill.option_gross:.2f} "
            f"points={fill.futures_points:.2f} charges_inr={fill.charges:.2f}"
        )
    return " | ".join(parts)


def _orders_text(rows: list[sqlite3.Row]) -> str:
    parts: list[str] = []
    for row in rows:
        bit = f"{row['leg']} {row['status']} qty={row['quantity']}"
        avg = float(row["avg_price"] or 0)
        trigger = row["trigger_price"]
        if avg:
            bit += f" avg={avg:.2f}"
        if trigger:
            bit += f" trg={float(trigger):.2f}"
        reason = str(row["reject_reason"] or "")
        if reason:
            bit += f" ({reason})"
        parts.append(bit)
    return " | ".join(parts)


def _sources(position: Position) -> str:
    found: list[str] = []
    for fill in position.fills:
        if fill.price_source not in found:
            found.append(fill.price_source)
    if len(found) > 1:
        return "mixed"
    return found[0] if found else ""


def _basis(notes: list[str], label: str) -> str:
    prefix = label + ":"
    for note in notes:
        if note.startswith(prefix):
            return note[len(prefix):].strip()
    return ""


def _filename(row_dates: list[date]) -> str:
    if not row_dates:
        return "orb-trades.csv"
    start, end = min(row_dates), max(row_dates)
    if start == end:
        return f"orb-trades-{start.isoformat()}.csv"
    return f"orb-trades-{start.isoformat()}-to-{end.isoformat()}.csv"


def _caption(
    signals: int,
    taken: int,
    closed: int,
    row_dates: list[date],
    first: date | None,
    last: date | None,
) -> str:
    if row_dates:
        span = f"{min(row_dates).isoformat()} to {max(row_dates).isoformat()}"
    elif first is not None and last is not None:
        span = f"{first.isoformat()} to {last.isoformat()}"
    else:
        span = "no rows"
    return (
        f"{signals} signal(s), {taken} taken, {closed} closed, {span}. "
        "Sum net_option_pnl_inr only where counted_in_performance is yes. "
        "Column definitions are the # lines at the top of the file."
    )


def _in_range(day: date, first: date | None, last: date | None) -> bool:
    if first is not None and day < first:
        return False
    return last is None or day <= last


def _row_date(record: dict[str, str]) -> date:
    return date.fromisoformat(record["trade_date"])


def _as_ist(when: datetime) -> datetime:
    if when.tzinfo is None:
        return when.replace(tzinfo=IST)
    return when.astimezone(IST)


def _stamp(when: datetime) -> str:
    return f"{_as_ist(when):%Y-%m-%d %H:%M:%S}"


def _num(value: float, places: int) -> str:
    return f"{value:.{places}f}"


def _yes(value: bool) -> str:
    return "yes" if value else "no"
