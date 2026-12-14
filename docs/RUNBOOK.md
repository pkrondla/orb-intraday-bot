# ORB bot runbook

Paper-first. With `LIVE_MODE=live` and `LIVE_ARMED=true` the bot trades every market day on its
own (dry run or real). Real orders also need `DRY_RUN=false`. Send `/stop` to skip the rest of a
day and `/start` to allow it again.

## Daily (unattended)

NSSM services on the EC2 host:

| Service | Command | Purpose |
|---|---|---|
| `OrbBot` | `orb-bot serve` | Sleep until the next session, run it, reconcile, repeat |
| `OrbBotWatch` | `orb-bot watchdog` | Telegram alert if the heartbeat goes silent (never trades) |

Telegram commands (authorized chat only). `/help` lists them.

| Group | Commands |
|---|---|
| Status | `/status` (heartbeat, order mode, today's trading state, risk), `/mode`, `/version`, `/risk`, `/funds`, `/log [n]` |
| Today | `/today`, `/pnl [day\|week\|month]`, `/positions`, `/progress` (stops, targets and broker stop per position), `/signals`, `/orders` (with entry-versus-plan slippage), `/levels`, `/report`, `/export` (CSV of every signal and its trade; `/export week`, `/export month`, or `/export YYYY-MM-DD YYYY-MM-DD`) |
| Control | `/stop`, `/start`, `/start service`, `/exit <symbol>`, `/flatten`, `/rearm`, `/sl [symbol] +points\|on\|off`, `/reconcile`, `/clearhalt`, `/restart`, `/shutdown`, `/dryrun [on\|off]`, `/limits`, `/capital <amount>`, `/riskpct <percent>`, `/dailyloss <percent>`, `/maxlots <n>`, `/holidays`, `/holiday remove <YYYY-MM-DD>` |

- `/stop`: no new entries for the rest of today (open positions are still managed). It ends by
  itself at midnight and survives a restart. `/start` allows entries again the same day.
  `/pause` and `/resume` are the same commands.
- `/exit <symbol>` closes one open position (the full symbol, or a unique part such as `24500CE`).
  It runs at once. If you already closed it at Groww, the next poll / `/reconcile` books the
  close at the live premium and does not sell. Do not `/rearm`.
  No command asks for a confirmation code, so only the authorized chat can send them.
- `/sl` changes the stop on open positions. Leave out the symbol and it applies to every open
  position. `/sl +20` moves the futures stop 20 points further from entry and widens the Groww
  crash net by the same distance. `/sl off` stops the futures hard stop, the close-through exit
  and the option crash-net check, and cancels the Groww order so it is not placed again (a dead
  process will not sell). `/sl on` turns those back on and places the Groww order. T1, T2, the
  rupee ladder and square-off still run. While the stop is on, cancelling the Groww order by
  hand gets a new one on the next price poll. `/sl` needs a running session; `/sl` with no
  arguments only shows the current stops.
- `/rearm` puts the broker-side stop back on open positions that lost it. It does not turn a
  stop back on after `/sl off` (use `/sl on`). `/reconcile` checks the
  bot's books against the broker (or the dry-run ledger) now. If the broker already shows 0,
  it books the close and does not place T1 or SL sells. `/exit`, `/rearm` and `/reconcile`
  work while a session is running; between sessions they say so.
- `/clearhalt` clears the kill switch or a reconciliation entry block. Check the broker first.
- `/restart` ends the session and the OrbBot Windows service; NSSM starts it again. Open
  positions and their broker stops are restored on startup.
- `/shutdown` (or `/stop service`) ends the session and leaves OrbBot down. NSSM does not
  start it again (Python exit 64 → launcher `exit $LASTEXITCODE` → NSSM `AppExit 64 Exit`).
  Open positions and broker stops stay as they are. Bring it back with Telegram
  `/start service` (or `/start bot`); OrbBotWatch listens while OrbBot is down. You can still
  use `nssm start OrbBot` on the host. A deploy also starts it. Other Telegram commands need
  OrbBot running. The watchdog stays quiet for an intentional shutdown (no SILENT alerts).
- **Groww token cooldown** (`TokenCooldownError: … Ns left`): do **not** `/restart`. Send
  `/shutdown` — the reply includes how long is left and the IST clock time to wait until —
  then `/start service` once that time has passed. `/restart` during the pause only renews
  failed starts and Telegram alerts.
- `/dryrun` shows DRY_RUN and where it comes from. `/dryrun off` switches to REAL orders and
  `/dryrun on` back to a dry run. No code is asked. It saves the choice in `data/DRY_RUN_OVERRIDE`,
  restarts the bot, and refuses while a position is open (close it first) or when real orders are not
  possible (LIVE_MODE not live, LIVE_ARMED false, no credentials). The choice replaces the GitHub
  `DRY_RUN` value and survives a redeploy until you change it with `/dryrun` again; `/mode` and the
  startup message say which one is in force.
- Money limits: `/limits` shows capital, risk per trade, the daily loss limit, the lot cap and the R
  ladder arm, with the rupee amounts and where each value comes from. `/capital 750000` (or `7.5L`), `/riskpct 1.5`, `/dailyloss 2`,
  `/maxlots 2` and `/rladder 2` change one of them at once, with no restart and no redeploy. The next entry uses
  the new value; a trade already open is not touched. Each is saved in `data/LIMITS_OVERRIDE.json` and kept across
  restarts and deploys. `/capital reset` (or `/limits reset` for all of them) goes back to the default,
  which is the GitHub variable (`CAPITAL_INR`, `RISK_PER_TRADE_PCT`, `DAILY_LOSS_LIMIT_PCT`,
  `MAX_LOTS_PER_TRADE`, `R_LADDER_ARM`; percentages as `1.5` for 1.5%) or, if that is unset, `config/*.yaml`.
  Ranges (to catch a typing slip): capital Rs 10,000 to Rs 10 crore, risk per trade 0.05% to 5%, daily
  loss limit 0.1% to 10%, lots 1 to 50, R ladder arm 1 or 2. If the new daily loss limit is already below today's loss, the kill
  switch trips and positions are flattened. The lot count is "risk budget / (stop points x lot size)",
  capped by `/maxlots`, so raise both to trade more than one lot.
- `/holidays` lists the weekday holidays still in force (the file in `config/holidays.yaml` minus
  any date removed from Telegram) and when the next session is. Weekends are always closed.
  `/holiday remove 2026-11-09` treats that date as a trading day. The choice is saved in
  `data/HOLIDAYS_REMOVED.json` and kept across a restart and a deploy. If the bot is waiting
  because of that date, the session starts on the next check while the market window is open.
- `/log` shows the last lines of today's log with tokens and secrets masked.
- Every control command leaves an `operator_command` line in the JSONL log.

## Restart

```powershell
nssm restart OrbBot
nssm restart OrbBotWatch
C:\orb-bot\.venv\Scripts\python.exe -m orb_intraday_bot status
```

Open positions are restored from SQLite. A mid-day restart catches up on candles and marks
stale signals as MISSED (never entered late). Telegram `/restart` does the same for OrbBot.

## Shutdown

Telegram `/shutdown` (or `/stop service`) stops OrbBot and leaves it down. Confirm on the host
with `nssm status OrbBot` → `SERVICE_STOPPED`. If it comes back as `STARTED` immediately,
the launcher is not passing exit 64 (redeploy, or add `exit $LASTEXITCODE` after the Python
line in `C:\orb-bot\start-orb-bot.ps1`). To start it again, send **`/start service`** (OrbBotWatch
handles it). On the host you can still run:

```powershell
nssm start OrbBot
```

A deploy also starts it. While OrbBot is down, only `/start service` (and a short `/help`) work
via OrbBotWatch.

## Flatten

1. Telegram: `/flatten` (runs at once), or
2. CLI on the host: `python -m orb_intraday_bot flatten`, or
3. Create `C:\orb-bot\data\FLATTEN`

The running session closes every open position **this bot owns**. On a shared Groww account it
never cancels the other bot's orders (ORB- reference prefix only).

## Broker down

- Data errors are retried; three in a row alert on Telegram.
- Stall (no candle) alerts after `runtime.stall_alert_sec`.
- If live and the bot dies, the **broker-side stop-loss** protects the position. The watchdog
  only alerts; it does not trade.

## Rollback

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\orb-bot\scripts\deploy\Rollback-OrbBot.ps1
```

Or revert the bad commit on `main` and re-run the CD workflow (it always deploys `main`). A deploy can run at any time, including during
market hours or with positions open: the service restarts, restores open positions from SQLite,
re-arms their broker stops and reconciles. It misses nothing already saved, but the bot is not
watching the market for the few seconds the restart takes, so avoid it in the middle of a fast
move when a position is open.

## Rotate keys

1. Create a new Groww API key (or keep using the existing `GROWW_TOTP_*` key).
2. Update GitHub Secrets (`GROWW_TOTP_*`; optionally `GROWW_TRADING_TOTP_*` to override).
3. Redeploy (or edit `C:\orb-bot\.env` and 
ssm restart OrbBot`).
4. Revoke the old key in Groww.

## Staged rollout checklist

| Stage | How | Exit check |
|---|---|---|
| 1. Paper on EC2 | `LIVE_MODE=paper` (default), run 4 weeks | `FORWARD_TEST.md` operational criteria |
| 2. Shadow | `LIVE_MODE=shadow` | Shadow fills vs modelled within tolerance |
| 3. Dry run on the live market | `LIVE_MODE=live`, `LIVE_ARMED=true`, `DRY_RUN=true` | Two or more weeks of clean sessions (see below) |
| 4. Live 1 lot | Same, with `DRY_RUN=false` | Daily review; risk limits in `config/risk.yaml` |
| 5. Scale | Raise `max_lots_per_trade` only by changing `config/risk.yaml` and redeploying | Written go/no-go |

There is no morning confirmation: once the settings are on, every market day trades. If
`LIVE_ARMED` is false or credentials are missing the bot runs as paper and says so on Telegram.

## Dry run and live: what the bot does

`DRY_RUN=true` and `DRY_RUN=false` run **the same code**. The only difference is the last step:
the call that sends the order to Groww is replaced by a simulation that fills against the real
bid/ask. Everything else is shared, and the logs, database and Telegram messages look the same
(the `mode` column says `dry_run` or `live`).

Per trade:

1. **Entry.** The signal is planned as before. The risk gate checks the day limits, the option
   bid/ask spread (max 5%), that the ask has not run more than 2% above the plan, and the funds.
   One limit buy is sent 2% above the ask. If it has not filled after 10 seconds it is cancelled
   and the trade is skipped (never chased, no market fallback). A partial fill is sold straight
   back.
2. **Broker crash net.** Straight after the fill a stop-loss sell is placed at the broker, at
   `fill − 35 × max(|delta|, 1.0) − 10` option points (never tighter than the plan SL). A
   worse fill never pulls it closer. The real SL is the futures level; this order is only
   there if the bot is late or the premium collapses. It is never raised after a worse fill.
3. **Exits.** The bot decides when, on futures (hard stop, close stop, T1). To exit it
   cancels the net, sells with a limit just under the bid, waits 6 s, then sells at market. It
   never sells while it cannot confirm the net is gone. If the net itself was executed, that is
   booked as `BROKER_STOP`.
4. **Last entry / square-off.** No new entries after `last_entry_time` (14:45 IST; on a weekly
   option expiry session, `last_entry_time_expiry` 14:15). At `square_off_time` (15:20) every
   executed position is closed and no new entry is taken. Paper positions keep the 15:30 close.
   Live/dry-run entries also reject a wide option spread, ask slip above
   `max_entry_slip_option_points`, ask-based option R:R below `min_ask_option_rr`, or
   `delta_out_of_band` when `reject_delta_out_of_band` is on.
5. **Reconciliation.** Every minute the bot compares what it thinks it holds with the broker (in
   a dry run: with the simulated ledger). A mismatch **blocks new entries and alerts, and never
   sells anything**. A buy that filled with no position on record is also reported.

### Checking a dry-run day

- Telegram: the entry, exit and square-off messages, and no `CRITICAL` alert.
- `/today` and `/report` as usual. Positions with `order_mode = dry_run` are the dry-run trades.
- The database (`data/paper_trades.sqlite`): table `orders` has every simulated order (`mode = 'dry_run'`,
  legs `ENTRY`, `PROTECT`, `EXIT`, `FLATTEN`), `events` has the order timeline.
- The JSON log (`logs/orb-bot-<day>.jsonl`): `order_sent`, `entry_filled`, `entry_vetoed`,
  `exit_filled`, `reconcile_mismatch`.
- Compare `planned_entry` with `entry_ltp` on each position: that is the slippage a real order
  would have had.
- Every session should end with no open position and no `CRITICAL` alert.

### Known limits (read before turning `DRY_RUN` off)

- The dry run proves the logic, the quotes, the timing and the alerts. It cannot prove the Groww
  order calls themselves (field names for positions and funds, how a stop-loss-limit order is
  accepted, rejection messages). Those are checked for the first time with `DRY_RUN=false`.
  Start with one lot and watch the first trades.
- Sharing the Groww account with `GrowwBot` means reconciliation can only detect that the
  broker holds *less* than the bot expects, not more.
- The dry run fills the whole quantity at the best bid or ask. A real order on a thin option can
  fill worse or partly.

## Kill switch

Trips on daily loss limit (1% of capital) or 2 consecutive losses (defaults in `config/risk.yaml`).
When tripped: no new entries, `data/FLATTEN` is written, Telegram kill-switch alert. A flatten
that cannot complete (the sale does not fill) is retried on every poll and ends in a `CRITICAL`
alert if anything is still open at the end of the session.

A reconciliation mismatch is different: it only blocks new entries and alerts, because selling
into a mismatch could do harm. Check the broker, fix it, then restart the service.
