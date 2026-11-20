"""Serve loop and watchdog: idle sleep, stop file, dead-man alert."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from pydantic import SecretStr

from orb_intraday_bot.app.context import AppContext
from orb_intraday_bot.app.serve import (
    SERVICE_OFF_EXIT,
    ServeState,
    serve_loop,
    service_off_path,
    should_stop,
    stop_file_path,
    write_service_off,
)
from orb_intraday_bot.app.watchdog import check_once, in_market_hours
from orb_intraday_bot.config.settings import Settings, StrategyConfig
from orb_intraday_bot.core.clock import IST, FixedClock
from orb_intraday_bot.risk.engine import RiskEngine
from orb_intraday_bot.runtime.alerts import Alerts
from orb_intraday_bot.runtime.live import RunOutcome
from orb_intraday_bot.runtime.monitor import write_heartbeat
from orb_intraday_bot.runtime.telegram_commands import CommandBus
from tests.runtime_support import Recorder


def _ctx(tmp_path: Path) -> AppContext:
    settings = Settings.model_construct(
        data_dir=tmp_path,
        telegram_bot_token=SecretStr(""),
        telegram_chat_id="",
        healthcheck_url="",
        live_mode="paper",
        live_armed=False,
        strategy_config_path=Path("config/default.yaml"),
    )
    return AppContext(settings, StrategyConfig(), tmp_path)


def test_stop_file_halts_serve(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    state = ServeState(bus=CommandBus(), risk=RiskEngine())
    assert not should_stop(ctx.data_dir, state)
    stop_file_path(ctx.data_dir).write_text("x", encoding="utf-8")
    assert should_stop(ctx.data_dir, state)


def test_service_off_file_halts_serve(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    state = ServeState(bus=CommandBus(), risk=RiskEngine())
    write_service_off(ctx.data_dir, True)
    assert should_stop(ctx.data_dir, state)
    assert service_off_path(ctx.data_dir).exists()


def test_serve_loop_runs_one_session_and_stops(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    notes = Recorder()
    clock = FixedClock(datetime(2026, 10, 16, 9, 0, tzinfo=IST))  # Friday session start
    calls: list[date] = []

    def session(c, n, s, cl, sl):  # noqa: ANN001
        calls.append(cl.now().date())
        return RunOutcome(0, "ok")

    sleeps: list[float] = []

    def sleep(sec: float) -> None:
        sleeps.append(sec)
        # After the session, jump past any further waits by requesting stop.
        stop_file_path(tmp_path).write_text("stop\n", encoding="utf-8")

    code = serve_loop(
        ctx,
        clock=clock,
        sleep=sleep,
        notifier=notes,
        session=session,
        max_sessions=1,
        idle_step_sec=1,
        holidays=frozenset(),
    )
    assert code == 0
    assert calls == [date(2026, 10, 16)]
    assert any("STARTED" in m for m in notes.messages)
    assert any("STOPPED" in m for m in notes.messages)


def test_serve_loop_exits_stay_down_when_service_off(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    notes = Recorder()
    clock = FixedClock(datetime(2026, 10, 16, 9, 0, tzinfo=IST))

    def session(c, n, s, cl, sl):  # noqa: ANN001
        write_service_off(tmp_path, True)
        s.stop_requested = True
        return RunOutcome(130, "stopped on request")

    code = serve_loop(
        ctx,
        clock=clock,
        sleep=lambda _s: None,
        notifier=notes,
        session=session,
        max_sessions=1,
        idle_step_sec=1,
        holidays=frozenset(),
    )
    assert code == SERVICE_OFF_EXIT
    assert service_off_path(tmp_path).exists()
    assert any("service left down" in m for m in notes.messages)


def test_in_market_hours() -> None:
    assert in_market_hours(datetime(2026, 10, 16, 10, 0, tzinfo=IST))
    assert not in_market_hours(datetime(2026, 10, 16, 8, 0, tzinfo=IST))
    assert not in_market_hours(datetime(2026, 10, 16, 16, 0, tzinfo=IST))


def test_watchdog_alerts_on_stale_heartbeat(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    notes = Recorder()
    alerts = Alerts(notes)
    now = datetime(2026, 10, 16, 11, 0, tzinfo=IST)
    write_heartbeat(
        tmp_path / "heartbeat.json",
        now=now - timedelta(seconds=200),
        status="running",
        last_candle=None,
        open_positions=0,
        errors=0,
        message="stuck",
    )
    alerted = check_once(
        ctx, alerts, now, holidays=frozenset(), ping=lambda _: None, last_alerted_at=None
    )
    assert alerted == now
    assert any("SILENT" in m for m in notes.messages)


def test_watchdog_ping_when_healthy(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    ctx.settings.healthcheck_url = "https://example.test/ping"  # type: ignore[misc]
    # Settings is frozen dataclass-like via pydantic - AppContext has settings as field
    # Rebuild with healthcheck
    settings = Settings.model_construct(
        data_dir=tmp_path,
        telegram_bot_token=SecretStr(""),
        telegram_chat_id="",
        healthcheck_url="https://example.test/ping",
        live_mode="paper",
        live_armed=False,
        strategy_config_path=Path("config/default.yaml"),
    )
    ctx = AppContext(settings, StrategyConfig(), tmp_path)
    notes = Recorder()
    alerts = Alerts(notes)
    now = datetime(2026, 10, 16, 11, 0, tzinfo=IST)
    write_heartbeat(
        tmp_path / "heartbeat.json",
        now=now,
        status="running",
        last_candle=None,
        open_positions=0,
        errors=0,
    )
    pings: list[str] = []
    check_once(ctx, alerts, now, holidays=frozenset(), ping=pings.append, last_alerted_at=None)
    assert pings == ["https://example.test/ping"]
    assert notes.messages == []


def test_watchdog_stays_quiet_when_service_is_off(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    write_service_off(tmp_path, True)
    notes = Recorder()
    now = datetime(2026, 10, 16, 11, 0, tzinfo=IST)
    alerted = check_once(
        ctx, Alerts(notes), now, holidays=frozenset(), ping=lambda _: None, last_alerted_at=None
    )
    assert alerted is None
    assert notes.messages == []


def test_orb_bot_is_down_when_service_off_or_not_running(tmp_path: Path) -> None:
    from orb_intraday_bot.app.watchdog import orb_bot_is_down

    ctx = _ctx(tmp_path)
    assert orb_bot_is_down(ctx, is_running=lambda _n: True) is False
    write_service_off(tmp_path, True)
    assert orb_bot_is_down(ctx, is_running=lambda _n: True) is True
    write_service_off(tmp_path, False)
    assert orb_bot_is_down(ctx, is_running=lambda _n: False) is True


def test_handle_down_command_starts_service_and_clears_marker(tmp_path: Path) -> None:
    from orb_intraday_bot.app.watchdog import handle_down_command
    from orb_intraday_bot.runtime.telegram_commands import Command, CommandKind

    ctx = _ctx(tmp_path)
    write_service_off(tmp_path, True)
    replies: list[str] = []
    started: list[str] = []
    stopped: list[bool] = []

    def start(name: str) -> tuple[bool, str]:
        started.append(name)
        return True, f"Starting {name}."

    handle_down_command(
        Command(CommandKind.START_SERVICE),
        ctx=ctx,
        reply=replies.append,
        start=start,
        on_starting=lambda: stopped.append(True),
    )
    assert not service_off_path(tmp_path).exists()
    assert started == ["OrbBot"]
    assert stopped == [True]
    assert replies == ["Starting OrbBot."]


def test_handle_down_command_rejects_other_commands(tmp_path: Path) -> None:
    from orb_intraday_bot.app.watchdog import handle_down_command
    from orb_intraday_bot.runtime.telegram_commands import Command, CommandKind

    ctx = _ctx(tmp_path)
    replies: list[str] = []
    handle_down_command(
        Command(CommandKind.STATUS), ctx=ctx, reply=replies.append, start=lambda _n: (True, "x")
    )
    assert "OrbBot is down" in replies[0]
    assert "/start service" in replies[0]


def test_watchdog_loop_drains_start_service_when_down(tmp_path: Path) -> None:
    from orb_intraday_bot.app.watchdog import watchdog_loop
    from orb_intraday_bot.runtime.telegram_commands import Command, CommandKind

    ctx = _ctx(tmp_path)
    write_service_off(tmp_path, True)
    notes = Recorder()
    started: list[str] = []

    # Inject a fake poller builder by putting a command on the bus after loop starts.
    # Drive one iteration with a pre-seeded bus via monkeypatch of build_command_poller.
    import orb_intraday_bot.app.watchdog as watch_mod

    bus_holder: dict[str, CommandBus] = {}

    class FakePoller:
        def start(self) -> None:
            return None

        def stop(self, timeout: float = 5.0) -> None:
            return None

    def fake_build(settings, bus, reply):  # noqa: ANN001
        bus_holder["bus"] = bus
        bus.put(Command(CommandKind.START_SERVICE))
        return FakePoller()

    original = watch_mod.build_command_poller
    watch_mod.build_command_poller = fake_build  # type: ignore[assignment]
    try:
        code = watchdog_loop(
            ctx,
            clock=FixedClock(datetime(2026, 10, 16, 11, 0, tzinfo=IST)),
            sleep=lambda _s: None,
            notifier=notes,
            max_iterations=1,
            poll_sec=0,
            is_running=lambda _n: False,
            start=lambda name: (started.append(name) or True, f"Starting {name}."),
        )
    finally:
        watch_mod.build_command_poller = original  # type: ignore[assignment]

    assert code == 0
    assert started == ["OrbBot"]
    assert not service_off_path(tmp_path).exists()
    assert any("Starting OrbBot" in m for m in notes.messages)
