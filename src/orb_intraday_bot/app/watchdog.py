"""Independent dead-man monitor.

A separate process from `orb-bot serve`. During market hours it reads the heartbeat; if the
heartbeat is stale or the status is `error`, it alerts on Telegram. It never places orders
(confirmed: alert only; broker-side stops protect live positions).

While OrbBot is down (SERVICE_OFF or the Windows service not running), this process listens
for `/start service` so the operator can bring OrbBot back without logging onto the host.
"""

from __future__ import annotations

import logging
import time
import urllib.request
from collections.abc import Callable
from datetime import date, datetime
from datetime import time as dt_time

from orb_intraday_bot.app.context import AppContext, load_context
from orb_intraday_bot.app.serve import service_off_path, write_service_off
from orb_intraday_bot.app.service_control import (
    ORB_BOT_SERVICE,
    IsRunningFunc,
    StartFunc,
    is_service_running,
    start_service,
)
from orb_intraday_bot.core.clock import IST, Clock, SystemClock
from orb_intraday_bot.runtime.alerts import Alerts
from orb_intraday_bot.runtime.calendar import is_trading_day
from orb_intraday_bot.runtime.holiday_overrides import active_holidays
from orb_intraday_bot.runtime.monitor import ACTIVE_STATUSES, ALIVE_WITHIN_SEC, read_heartbeat
from orb_intraday_bot.runtime.notify import Notifier, build_routed_notifier, send_reply
from orb_intraday_bot.runtime.telegram_commands import (
    Command,
    CommandBus,
    CommandKind,
    TelegramCommandPoller,
    build_command_poller,
)

log = logging.getLogger("orb.watchdog")
MARKET_OPEN = dt_time(9, 15)
MARKET_CLOSE = dt_time(15, 35)
POLL_SEC = 30
# How long after a stale heartbeat before we alert (slightly above ALIVE_WITHIN_SEC).
STALE_SEC = ALIVE_WITHIN_SEC + 30
COOLDOWN_SEC = 300          # do not re-alert more often than this

_DOWN_HELP = (
    "OrbBot is down. Send /start service (or /start bot) to start it again. "
    "Other commands need OrbBot running."
)


SleepFunc = Callable[[float], None]
PingFunc = Callable[[str], None]


def _urllib_ping(url: str) -> None:  # pragma: no cover - network
    request = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(request, timeout=10) as response:   # noqa: S310
        response.read()


def in_market_hours(now: datetime) -> bool:
    local = now.astimezone(IST)
    return MARKET_OPEN <= local.time() <= MARKET_CLOSE


def orb_bot_is_down(
    ctx: AppContext,
    *,
    is_running: IsRunningFunc = is_service_running,
) -> bool:
    """True when OrbBot should not own Telegram (stay-down marker or service not running)."""
    if service_off_path(ctx.data_dir).exists():
        return True
    return not is_running(ORB_BOT_SERVICE)


def handle_down_command(
    command: Command,
    *,
    ctx: AppContext,
    reply: Callable[[str], None],
    start: StartFunc = start_service,
    on_starting: Callable[[], None] | None = None,
) -> None:
    """Handle a Telegram command while OrbBot is down. Only /start service starts it."""
    if command.kind is CommandKind.HELP:
        reply(_DOWN_HELP)
        return
    if command.kind is CommandKind.START_SERVICE:
        write_service_off(ctx.data_dir, False)
        if on_starting is not None:
            on_starting()
        ok, message = start(ORB_BOT_SERVICE)
        log.info("start service via watchdog: ok=%s %s", ok, message)
        reply(message if ok else f"ORB bot: {message}")
        return
    if command.kind is CommandKind.SHUTDOWN:
        reply("OrbBot is already down. Send /start service when you want it back.")
        return
    reply(_DOWN_HELP)


def check_once(
    ctx: AppContext,
    alerts: Alerts,
    now: datetime,
    *,
    holidays: frozenset[date] | None = None,
    ping: PingFunc | None = None,
    last_alerted_at: datetime | None = None,
) -> datetime | None:
    """Return the new last_alerted_at (or the previous one if nothing was sent)."""
    day = now.astimezone(IST).date()
    closed = holidays if holidays is not None else active_holidays(ctx.data_dir)
    if not is_trading_day(day, closed) or not in_market_hours(now):
        return last_alerted_at

    if service_off_path(ctx.data_dir).exists():
        return last_alerted_at              # /shutdown: the service is down on purpose

    info = read_heartbeat(ctx.data_dir / ctx.cfg.runtime.heartbeat_file)
    silent = False
    message = ""
    age: float = 0.0
    status = "missing"
    if info is None:
        silent = True
        message = "No heartbeat file."
        age = float(STALE_SEC)
    else:
        age = info.age_sec(now)
        status = info.status
        if status == "error":
            silent = True
            message = info.message or "status=error"
        elif status in ACTIVE_STATUSES and age > STALE_SEC:
            silent = True
            message = info.message or f"last status={status}"
        elif (
            status == "finished"
            and in_market_hours(now)
            and now.astimezone(IST).time() < dt_time(15, 25)
        ):
            # Finished too early on a trading day.
            silent = True
            message = "Session finished before market close."

    if silent:
        if last_alerted_at is None or (now - last_alerted_at).total_seconds() >= COOLDOWN_SEC:
            alerts.silent(age, status, message)
            last_alerted_at = now
    else:
        # Healthy: optional external healthcheck ping.
        url = getattr(ctx.settings, "healthcheck_url", "") or ""
        if url and ping is not None:
            try:
                ping(url)
            except Exception as exc:
                log.warning("Healthcheck ping failed: %s", type(exc).__name__)
    return last_alerted_at


def watchdog_loop(
    ctx: AppContext,
    *,
    clock: Clock | None = None,
    sleep: SleepFunc | None = None,
    notifier: Notifier | None = None,
    ping: PingFunc | None = None,
    max_iterations: int | None = None,
    poll_sec: float = POLL_SEC,
    is_running: IsRunningFunc = is_service_running,
    start: StartFunc = start_service,
) -> int:
    clock = clock or SystemClock()
    sleep = sleep or time.sleep
    notifier = notifier or build_routed_notifier(ctx.settings, async_outbox=False)
    alerts = Alerts(notifier)
    last_alerted: datetime | None = None
    iterations = 0
    bus = CommandBus()
    poller: TelegramCommandPoller | None = None

    def reply(text: str) -> None:
        send_reply(notifier, text)

    def stop_poller() -> None:
        nonlocal poller
        if poller is not None:
            poller.stop()
            poller = None

    try:
        while True:
            down = orb_bot_is_down(ctx, is_running=is_running)
            if down and poller is None:
                poller = build_command_poller(ctx.settings, bus, reply)
                if poller is not None:
                    poller.start()
                    log.info("Telegram listening for /start service (OrbBot is down)")
            elif not down:
                stop_poller()

            if poller is not None:
                for command in bus.drain():
                    handle_down_command(
                        command,
                        ctx=ctx,
                        reply=reply,
                        start=start,
                        on_starting=stop_poller,
                    )

            last_alerted = check_once(
                ctx, alerts, clock.now(), ping=ping or _urllib_ping,
                last_alerted_at=last_alerted,
            )
            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                return 0
            sleep(poll_sec)
    except KeyboardInterrupt:
        return 130
    finally:
        stop_poller()


def main() -> int:  # pragma: no cover - process entrypoint
    ctx = load_context()
    return watchdog_loop(ctx)
