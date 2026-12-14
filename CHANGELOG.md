# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/). Versions follow
[Semantic Versioning](https://semver.org/). The strategy rules are versioned with the code: a
change to a rule, a stop, a target or sizing is at least a MINOR release.

## [Unreleased]

### Added
- Telegram `/sl [symbol] +points|on|off` widens the stop on open positions, or turns it off
  and back on. Leaving out the symbol changes every open position. Off cancels the Groww
  crash-net order and does not replace it. On places it again. A Groww stop cancelled by hand
  is still replaced on the next poll while the stop is on.

## [0.33.0] - 2026-12-10

### Added
- `TELEGRAM_ALERT_CHAT_ID`: trade alerts go to that channel. `TELEGRAM_CHAT_ID` stays the private chat for commands and replies. Unset, alerts keep using the private chat.
- Live/dry-run entry quality gates: max ask slip vs plan LTP
  (`max_entry_slip_option_points`, default 5), min ask-based option R:R
  (`min_ask_option_rr`, default 0.75), and optional reject of
  `delta_out_of_band` (`reject_delta_out_of_band`, default false).
- `last_entry_time` (14:45 IST) and `last_entry_time_expiry` (14:15) so new
  trades are not opened near the close; `square_off_time` stays 15:20.
- Telegram `/whipsaw on|off|status|reset` toggles **structure** whipsaw only
  (2LL/3LL/2HH/3HH). Additional whipsaw follow-ups are unchanged. Saved in
  `data/SETUPS_OVERRIDE.json` across restart.
- Telegram / status text labels whipsaws explicitly:
  `STRUCTURE_WHIPSAW · structure (2LL/3LL/2HH/3HH)` vs
  `ADDITIONAL_WHIPSAW · additional (ORB/Case/trap follow-up)`;
  `WHIPSAW_CANCELLED` / rejection events say they are the additional follow-up
  tracker.

### Changed
- Additional whipsaw tracking also arms on **Case 1 / Case 2** (not only ORB confirm /
  trap reverse-retest). Same level+direction is not double-armed. If a parent is
  hard-stopped or broker-netted during a shakeout while ORH/ORL still holds,
  `ADDITIONAL_WHIPSAW` is the continuation re-entry (notes: stay with the level stop;
  do not undo a broker fill).
- Session zone comes from **OR location** vs R1/S1: whole OR above R1 → bullish,
  whole OR below S1 → bearish, else neutral (straddles no longer use majority).
  Locked once ORH and ORL are fixed. Price crossing R1/S1 no longer flips the zone.
- Zone filter restored: bullish → no shorts; bearish → no longs; neutral allows both.
- **Option A:** T1/T2 use the **price region at entry** vs R1/S1
  (`classify_zone(entry)`), not the locked OR session zone. OR-neutral days can
  still take bullish (or bearish) targets when the signal is above R1 (or below
  S1). Cards show `targets BULLISH` / `targets BEARISH` when that differs from
  the session zone.
- Targets: **T2** = nearest named level ≥ **1R** ahead (neutral
  `{ORL, ORH, P, S1, R1}`; bullish `{ORL, ORH, R2, R3, R4}`; bearish
  `{ORL, ORH, S2, S3, S4}`); **T1** = **50%** of the way from entry to T2.
  No qualifying level → plan reject. The old neutral 1.25R scalp and
  “next level beyond T1” runner are dropped. Per-setup `target_ref` and the
  R2/S2 mandatory T1 ceiling stay dropped.
- Booking is **80% at T1 / 20% runner** (`targets.t1_book_fraction`, default 0.8).
- Golden replay: signals 558 → 558. Trades 244 → 237. Fill-points 2921.4 →
  4384.6, charges 24128.02 → 24086.61. (Closer T1 / nearer T2; fewer neutral
  plans without a ≥1R level.)

## [0.32.0] - 2026-12-01

### Changed
- Neutral zone no longer hard-blocks aggressive entries (Case 1/2, consolidation).
  Those trades use T1 at 1R and the normal T2 runner (capped at R1/S1), with
  normal risk-based lot sizing. Reverse-retest and other standard entries are
  unchanged.
- Golden replay: 545 signals unchanged. Trades 215 → 244. Fill-points 625.7 →
  2002.3, charges 25075.11 → 24688.13. 30 sessions move. Neutral-zone trades
  91 → 123 (Case 1 34 → 87, Case 2 13 → 23). T1 exits 31 → 59, T2 5 → 16,
  hard stops 89 → 96, R-ladder 22 → 19, EOD 23 → 31. Lot-weighted futures
  points -1079.5 → 905.6.
- Live fill accounting prefers Groww `average_fill_price` for entry and exit P&L
  (and therefore the daily-loss switch). After a fill that still shows avg 0, the
  venue keeps polling for the real VWAP before booking. A FILLED order whose avg
  was only a limit/trigger fallback is upgraded when the broker average appears.
  Flat-at-broker exits use the stop/exit order average, not option LTP.

### Fixed
- December no longer stops the bot with Groww's `Year cannot be in the future`
  when `get_expiries` is asked for January of the next calendar year. The next-
  year call is skipped when Groww rejects it, and listed CE/PE expiries from the
  instruments dump fill the gap so late-December weeklies still resolve.

### Added
- `orb-bot export` and Telegram `/export` send one CSV of every recorded signal
  and its trade (the plan, the fills, the orders, and why a signal was not taken).
  The file defines its own columns, so it can be analysed without the codebase.

## [0.31.0] - 2026-11-30

### Changed
- The option R ladder's first lock is configurable. `targets.r_ladder_arm` is 1
  or 2 (default 1). At that R the option stop moves to the entry premium; each
  later whole R leaves it one R behind. The arm is copied onto the position at
  entry, so a trade already open keeps its own arm. `/rladder 1`, `/rladder 2`
  and `/rladder reset` change the next entry and are kept across a restart.
  `R_LADDER_ARM` is the optional GitHub default.
- Golden replay: 545 signals unchanged. Trades 209 → 215. Fill-points 1414.5 →
  625.7, charges 24329.22 → 25075.11. 32 sessions move. Breakeven exits 14 → 42,
  R-ladder exits 14 → 22, hard stops 97 → 89, T1 exits 38 → 31. Lot-weighted
  futures points 1265.3 → -1079.5.

## [0.30.0] - 2026-11-09

### Changed
- A target named in the notes is used as T1, including in the neutral zone.
  A bear trap long targets ORH and a bull trap short targets ORL. Consolidation
  keeps the nearer of the OR projection and a pivot. A fake break keeps the
  opposite end of the range. Case 1, Case 2, ORB, and a whipsaw have no notes
  target, so T1 stays a pivot.
- Golden replay: 545 signals unchanged. Trades 202 → 209. Fill-points 2103.7 →
  1414.5, charges 23889.28 → 24329.22. 28 sessions move. Lot-weighted futures
  points 1973.6 → 1265.3.

## [0.29.0] - 2026-11-09

### Changed
- The R ladder counts option rupees, the same 1R as the reward card:
  `(entry premium − sl_exit) × lots × lot size`. At 2R the option stop moves to
  the entry premium. At 3R it moves to 2R, at 4R to 3R, and so on. The new
  premium applies from the next poll. A closed candle does not move it. Replay
  models the premium from the futures range and uses the new stop on the next
  candle. The futures hard stop and the crash net stay where they were.
- Golden replay: 545 signals and 202 trades unchanged. Fill-points 2418.0 →
  2103.7, charges 23998.25 → 23889.28. Eight sessions move. R-ladder exits
  18 → 12, breakeven exits 8 → 12, end-of-day exits 34 → 36. Lot-weighted
  futures points 2284.8 → 1973.6.

## [0.28.0] - 2026-11-09

### Changed
- A trade is skipped when the futures distance to T1 is under that trade's 1R.
  1R is the hard stop: 35 points, or the nearer touch level. Exactly 1R is taken.
  The option ratio on the card is not used. The whole trade is skipped, before
  any order.
- Golden replay: 545 signals unchanged. Trades 230 → 202. Fill-points 2798.9 →
  2418.0, charges 25980.87 → 23998.25. 71 signals are rejected because T1 is
  under 1R. 52 of the old trades no longer open; 24 later trades take the freed
  slots. 30 sessions move. Lot-weighted futures points 3431.0 → 2284.8.

## [0.27.0] - 2026-11-07

### Changed
- A broken R2 or S2 no longer takes T1 at R4 or S4. T1 is the next pivot in
  front of the fill. When that pivot is closer than 1R (the 35-point hard stop),
  T1 is the pivot after it. Exactly 1R keeps the first pivot. R4 still closes a
  long and S4 a short, so the target is not set beyond them. The notes name R4
  or S4; this is the bot rule.
- Golden replay: 230 trades and 545 signals unchanged. Fill-points 2762.4 →
  2798.9, charges 25969.58 → 25980.87. Two sessions move (7 Sep, 24 Sep): a
  long that used to sit until the close now books T1 at the next pivot.

## [0.26.0] - 2026-11-04

### Changed
- Futures R ladder. 1R is the distance from the fill to the hard stop. At 2R the
  futures stop moves to the entry price. Each later whole R leaves the stop one
  whole R behind. 1R does not move it. The new price is used from the next bar,
  and a same-candle return through the old stop is still that old stop. The
  Groww crash net is not raised. `targets.r_ladder` (default on).
- Golden replay: 225 → 230 trades, fill-points 2452.5 → 2762.4, charges
  24979.17 → 25969.58. Signals stay 545. Sixteen sessions move. A trade that
  reaches 2R and comes back now scratches at entry, and a later rung stops one
  whole R behind; some of those used to stay open until the close. Five extra
  trades appear where that earlier exit freed the book.

## [0.25.0] - 2026-11-04

### Changed
- 2HH/3HH and 2LL/3LL no longer use the neutral-zone scalp, ORH/ORL as a pair, or
  the first pivot 10 points past the far edge of the opening range. The notes name
  no target for these patterns. Above ORH or below ORL, T1 is the nearest pivot at
  least 35 points in front. Inside the range, ORL (short) or ORH (long) is included,
  and any nearer line inside 35 points is skipped. T2 is the next pivot beyond T1.
  S2 still closes a short and R2 still closes a long.
- Golden replay: 224 → 225 trades, fill-points 2486.2 → 2452.5, charges
  24736.34 → 24979.17. Thirty sessions move. Structure trades book the 35-point
  line instead of the old opening-range pair or the pivot 10 points past it, and
  a later trade on those days moves with the open position.

## [0.24.0] - 2026-11-03

### Changed
- Futures prices that are compared with the tape sit on the 0.1 quote: pivots,
  stops, targets, triggers, entries, and candle OHLC. A formula leftover such as
  24315.85 is the level 24315.8, which is the tenth the card already shows. The
  3-point target band and the 35-point stop are unchanged. Option premiums stay
  on the 0.05 tick.
- Golden replay: 224 trades and 545 signals unchanged. Fill-points 2486.41 →
  2486.2, charges 24736.56 → 24736.34. Fills that sat a few hundredths off a
  pivot or a midpoint now book on the tenth. Two rejection notes (20 Aug R2,
  27 Aug S2) name that tenth. No trade was added or removed.

## [0.23.0] - 2026-11-03

### Changed
- An open Case 1 or Case 2 is closed when an ORB confirms on the same level in the
  opposite direction, and that ORB is opened on the confirmation candle. The fade
  is not closed on the earlier sign. It stays open when the ORB cannot be taken
  for another reason, or when the sale does not complete.
- Golden replay: 223 → 224 trades, fill-points 2061.3 → 2486.41, charges
  24635.01 → 24736.56. Seven sessions move (7 Aug, 19 Aug, 27 Aug, 3 Sep, 9 Sep,
  11 Sep, 28 Sep). Fades that had been held into the confirmed break are closed
  at that close instead of the 35-point stop, and the ORB is taken. Later trades
  that conflict with the new position move with it.

## [0.22.0] - 2026-11-02

### Changed
- Inside the opening range, a 2HH/3HH short no longer aims at S2. T1 is the first
  pivot at least 10 pts past ORL. Mirror: 2LL/3LL long inside OR has T1 at the first
  pivot past ORH. Beyond-OR structure (T1 ORH/ORL) is unchanged.
- Golden replay: 222 → 223 trades, fill-points 2003.3 → 2061.3, charges
  24452.37 → 24635.01. Two days move. 11 Sep: the 0.21.0 rule (2HH above ORH
  targets ORH, not S2) was never frozen; S2 was 9.4 pts away so the short was
  rejected, and it is now taken and hard-stopped (−15.8). 31 Aug: a 2LL long
  inside the range books T1 at S1 past ORH (+73.8 on 4 lots); the runner is
  still open at the close (+57.6).

## [0.21.3] - 2026-11-02

### Added
- `/shutdown` (also `/stop service`) stops the OrbBot Windows service and leaves it
  down. NSSM does not restart it. Bring it back with `nssm start OrbBot` on the host.
  `/restart` still recycles the service. Open positions and broker stops are kept.

## [0.21.2] - 2026-11-02

### Fixed
- If a position is closed by hand at Groww, reconcile / the next poll books it in the
  bot as MANUAL at the live premium. No SL or T1 sell is sent. A clean reconcile
  lifts the mismatch entry block.

## [0.21.1] - 2026-11-02

### Fixed
- Closing a position by hand at Groww no longer leaves the bot trying to replace the
  crash net. `/exit` books the close at the live premium when the broker already
  holds 0, then `/clearhalt` unblocks entries.

## [0.21.0] - 2026-11-02

### Changed
- A 2HH/3HH short still above ORH no longer aims at S2. T1 is ORH, T2 is ORL
  (2 Nov 2026 2HH at 23382, ORH 23344 / ORL 23241; S2 was 524 pts away).
- Mirror: 2LL/3LL long still below ORL has T1 at ORL, T2 at ORH.
  Neutral-zone structure is unchanged (nearest in-zone pivot).

## [0.20.1] - 2026-10-30

### Changed
- Telegram OPENED card shows reward rupees on T1 (and T2 when there is a runner),
  next to the existing risk figure.

## [0.20.0] - 2026-10-29

### Changed
- Strategy SL is the futures level only. The Groww CE/PE order is a true crash net:
  35 futures points converted at least 1:1 (not × delta), plus 10 option points of
  room. A premium wick no longer stops the trade while futures is still above SL
  (29 Oct 2LL long: BROKER_STOP at 127.40 / −19.5 pts; futures SL was 35 pts).
- R:R and lot sizing stay on 35 × delta. `OPTION_STOP` uses the same wide net.

## [0.19.1] - 2026-10-29

### Changed
- Telegram OPENED / BLOCKED labels now show pivot zone and trending-day status
  (`NEUTRAL · no trend`, `BULLISH · UPTREND`, …).

## [0.19.0] - 2026-10-29

### Changed
- Pivots stay reference. Longs below S1 and shorts above R1 are no longer
  blocked. OR setups (ORB, trap, 2LL/2HH, fake, extra whipsaw, R2/S2-as-OR)
  can fire in any zone. The only remaining zone block is aggressive entries
  (Case 1/2 and consolidation) inside R1–S1.
- Golden replay: 196 → 222 trades, fill-points 1693.7 → 2003.3.

## [0.18.0] - 2026-10-28

### Changed
- T2 is back as a **one-lot runner**: T1 ± OR-range (ORH − ORL), or the nearer pivot
  beyond T1, capped at R4/S4 (R5/S5 when T1 is already R4/S4). Neutral-zone T2
  stops at R1/S1. If there is no room, T2 = T1 and the whole position closes at T1.
- Booking: 1 lot closes all at T1. 2 or more lots book all but one at T1; the
  leftover lot runs to T2. After T1 the futures stop on the runner moves to entry.
  The Groww crash net stays put.
- T1 remains the notes Target. Both levels still fire 3 points in front.
- Golden replay: 198 → 196 trades, fill-points 345.05 → 1693.7. The runner restores a
  second fill on trades that reach T2; 1-lot trades still close all at T1.

## [0.17.0] - 2026-10-28

### Changed
- T1 is the notes' single Target. Hitting it closes the whole position. The halfway
  scalp, 50% book, move-SL-to-cost and T2 are gone. Neutral-zone T1 is the nearest
  in-zone pivot. Trap / Case 1/2 T1 is the opposite OR, capped at R2/S2.
- ORB and R2/S2-as-OR stops match the notes: candle close back through the level, or
  35 points, whichever first. The trade is no longer skipped when the level is farther
  than 35 or closer than 10. Lots are sized on the 35-point hard stop.
- Broker CE/PE SL stays the crash net (same 35 × delta calculation). All strategy
  exits fire on futures.
- Golden replay: 182 → 198 trades, fill-points 2195.48 → 345.05. More trades because
  ORB is no longer skipped when the level is outside 10–35. Fewer points because T1
  closes the whole position at the notes Target instead of scalping then running to T2.

## [0.16.0]

### Changed
- Trap / Case 1/2 targets: ORL sitting on S2 (or ORH on R2, within 10 points) is one
  magnet. No halfway T1 into a 36-point window. T1 is a distinct pivot in front, else
  T2 itself. The 28 Oct Case 2 short (22671 → ORL 22635 ≈ S2) no longer scalps 18 points
  then moves the stop to cost.
- After T1 the Groww crash net stays put. Only the futures stop moves to entry. Raising
  the PE/CE trigger to the entry premium was filling immediately (28 Oct BROKER_STOP at
  233.55 while futures were still at T1).
- Live SL / T1 / T2 stay on the **futures** chart levels. A worse CE/PE fill no longer
  shifts the broker option stop closer to the market (that was stopping trades before
  ORH / the 35-pt stop). Groww holds a crash net at the unshifted plan SL or a 35-point
  conversion from the fill, whichever is lower. Extra rupee risk is allowed. The OPENED
  card shows the futures SL and labels the option price as the broker net.
- Neutral-zone targets are scalp-and-run for every standard setup: T2 is the nearest
  pivot still inside R1–S1 (P, else R1 / S1); T1 is the first magnet in front (ORH / ORL
  or a pivot), else halfway. R2 / S2 are not aims in this zone. Other zones keep the
  setup T2 table. Golden replay: 186 → 182 trades, fill-points 2655.74 → 2195.48.
- T2 fires when futures come within 3 points of the target (`targets.t2_proximity_points`),
  so an S2/R2 rejection that misses the print still books. Fill is at the band (or at T2 /
  the open if price traded through). The OPENED card still shows the chart level. Golden
  replay: same 186 trades, fill-points 2612.65 → 2655.74.
- ORB and R2/S2 breakout stops sit on the setup level (touch + close-through), not at a
  relocated 35-point line. The trade is skipped if that distance is under 10 or over 35
  points. Traps, structure, Case 1/2 and consolidation are unchanged.
- Telegram OPENED card: BUY now shows the futures price at signal time (same as SL / T1 / T2),
  so the four chart levels can be copied from one message. SL / T1 / T2 also name the level
  (ORL, P, S2, 35 pts, halfway) next to the prices.
- Telegram SL / T1 / T2 exits are the same card style: option fill and the futures price at
  the event, so the trigger can be marked on the chart.

### Fixed
- Groww stop fills that report quantity but `average_fill_price` 0 are no longer
  booked as a ₹0 sale (that turned a break-even PE stop into a −₹8,986 wipe).
  Fill price falls back to the stop trigger, then the limit, then entry. The
  already-stored 26 Oct books stay wrong until those fills are repaired.
- Bump certifi to 2026.10.19 (PYSEC-2026-4320). growwapi 1.5.0 still declares
  `certifi<2026.0.0`, so lock installs use `--no-deps` (the lock is a full freeze).
- EC2 deploy: stop OrbBot/OrbBotWatch with `sc.exe` (and a taskkill timeout)
  before git, never wait unbounded on `nssm stop`. Nested `powershell.exe`
  was keep-alived by WinRM until the 30-minute job cancel. Resolve `nssm.exe`
  to a real path (WinRM's `Get-Command nssm` has an empty `.Source`).
- Telegram `/help` (and other commands) in the ORB bot chat: drop a restrictive
  `allowed_updates` filter that could make `getUpdates` miss messages, clear any
  webhook before polling, and treat quoted/whitespace chat ids as the same chat.
- Telegram send on Windows EC2: use certifi's CA bundle for `api.telegram.org`
  (urllib's default store was failing with URLError while Groww's requests path
  still worked). `check --send-test-alert` now reports a failed send.

## [0.12.0] - 2026-10-17

More Telegram commands for the operator.

### Added
- Status: `/mode` (settings and what they resolve to), `/version`, `/risk` (limits, kill switch,
  entry block, `/stop` state), `/funds` (capital and available margin), `/log [n]` (tail of
  today's log with secrets masked). `/status` now also shows the order mode, today's trading
  state, the session state and the risk counters.
- Today: `/pnl [day|week|month]`, `/progress` (stops, targets, broker stop per position),
  `/signals`, `/orders` (with entry-versus-plan slippage), `/levels`.
- Control: `/exit <symbol>` (one position), `/rearm`
  (re-place a missing broker stop), `/reconcile` (check the books now), `/clearhalt` (clear the
  kill switch or entry block) and `/restart` (graceful service restart).
- `ExitReason.MANUAL` for `/exit`. Every control command writes an `operator_command` log line.
- `TradeStore.orders_for_day`, `PaperEngine.protect_all`, and `close_all(position_ids=...)`.
- Money limits from Telegram: `/limits`, `/capital <amount>`, `/riskpct <percent>`,
  `/dailyloss <percent>` and `/maxlots <n>` change capital, risk per trade, the daily loss limit and
  the lot cap at once, without a restart or redeploy. Saved in `data/LIMITS_OVERRIDE.json`; `reset`
  restores the default. New optional GitHub variables `CAPITAL_INR`, `RISK_PER_TRADE_PCT`,
  `DAILY_LOSS_LIMIT_PCT` and `MAX_LOTS_PER_TRADE` set the defaults. Ranges are enforced.
  `RiskEngine.recheck_daily_loss` trips the kill switch when a new limit is already breached.
- `/dryrun [on|off|status]`: show or switch `DRY_RUN` from Telegram, without a code. It saves
  `data/DRY_RUN_OVERRIDE` and restarts the bot. It refuses while a position is open, and refuses
  real orders unless live mode, `LIVE_ARMED` and credentials are all in place. The saved choice
  replaces the `DRY_RUN` environment value until changed again.

- The first EC2 deploy failed to create the `OrbBot` NSSM service: `Invoke-Native`'s
  `$Name` parameter shadowed the service name inside the scriptblocks, so `nssm install`
  never created `OrbBot`. The helper's label is now `$Label`.

### Changed
- No Telegram command asks for a confirmation code any more. `/flatten`, `/exit`,
  `/clearhalt` and `/restart` run as soon as the authorized chat sends them. `/help` lists
  every command with its purpose.
- The deploy workflow no longer refuses to run between 09:00 and 15:45 IST or while positions are
  open, and the `force` input is gone. A deploy restarts the services, which restore open
  positions, re-arm broker stops and reconcile.

### Fixed
- A flatten request made while nothing was open used to mark the flatten as done for the whole
  session and leave the `FLATTEN` marker behind, so a later `/flatten` did nothing and the next
  day's first trade could be flattened at once. A request with nothing to close is now spent and
  the marker removed.
- The session banner said "when armed today, paper otherwise" (a leftover of the daily `/arm`).

## [0.11.0] - 2026-10-17

Dry run and live order path. Real orders stay off unless `DRY_RUN=false`.

### Added
- `DRY_RUN` setting (default `true`). With it true the bot runs exactly as live trading and only
  the broker order call is skipped (`DryRunVenue` fills against real bid/ask quotes). `DRY_RUN=false`
  sends real orders and needs `LIVE_MODE=live`, `LIVE_ARMED=true`, and credentials. There is no daily
  confirmation.
- `runtime/executor.py` (`LiveExecutor`): pre-trade risk gate (limits, spread, price sanity,
  funds), entry limit order with a 10 s timeout then cancel (never chased), partial fills sold
  back, broker-side protective stop kept in step with the position, exits (limit just under the
  bid, then market), partial-sale bookkeeping so nothing is sold twice, reconciliation with the
  broker, alerts and structured logs.
- Square-off at `risk.square_off_time` (15:20) for dry-run and live positions; no entries after it.
- `GrowwAccountReader` (funds and positions), `GrowwQuoteSource` (bid/ask), `AccountReadView`
  (the trading client with every order method removed).
- Schema v3: `orders.mode` and `events.mode` (`paper`, `dry_run`, `live`).
- `RiskEngine.block_entries` (blocks entries without a flatten) and `RiskEngine.rebuild`
  (today's counters after a restart). New risk limits for order timing in `config/risk.yaml`.

### Changed
- `LIVE_TRADING` is removed; `DRY_RUN` replaces it. The startup guard now refuses
  `DRY_RUN=false` unless live mode, `LIVE_ARMED` and credentials.
- No daily `/arm`. With the settings on, every market day trades. New `/stop` (no new entries for
  the rest of today, exits still managed) and `/start` (allow entries again today); a stop applies
  to that day only and survives a restart (`data/TRADING_OFF`). `/pause` and `/resume` are aliases.
  `/arm` and `/disarm` are gone. Operator commands (`/stop`, `/start`, `/flatten`) are now also
  handled while a session is running (before, only between sessions).
- A flatten that cannot sell is retried on every poll instead of being marked done. A session
  that ends with an open position raises a CRITICAL alert.

### Fixed
- `GrowwVenue` read the ordered quantity and the limit price as the fill; a cancel was assumed
  to have worked; a timeout while placing could leave an order untracked. The venue now reads
  `filled_quantity` and `average_fill_price`, confirms a cancel from the order status, and looks a
  timed-out order up by its reference before calling it rejected.

## [0.10.0] - 2026-10-16

Unattended paper service with Telegram, EC2 deploy, and live-order foundation (disarmed).

### Added
- Telegram notifier with retries, outbox, message split; command poller
  (`/status` `/today` `/positions` `/report` `/pause` `/resume` `/flatten` `/arm` `/disarm`).
- `orb-bot serve` (daily scheduler, NSE holidays, graceful stop) and `orb-bot watchdog`
  (dead-man Telegram alert only).
- GitHub Actions CD to Windows EC2 (WinRM + NSSM services `OrbBot` / `OrbBotWatch`),
  `docs/DEPLOY.md`, `docs/RUNBOOK.md`, `scripts/deploy/*`.
- Execution layer: `OrderIntent`, order state machine, `PaperVenue`, `ShadowVenue`,
  `OrderManager`, SQLite migrations (orders / order_fills / events).
- Risk engine (`config/risk.yaml`: 1 lot, 3 trades/day, 1% daily loss, halt after 2 losses),
  kill switch, staged arming (`LIVE_MODE` paper/shadow/live + daily `/arm`).
- `GrowwTradingClient` + `GrowwVenue` (separate trading key, ORB- reference reconciliation
  on a shared account). Live ships disarmed.

### Changed
- Direct commits to `main` are the working method (see `CONTRIBUTING.md`).
- Pivot inputs match TradingView (from the previous unreleased notes).

### Changed (pivot inputs now match TradingView; this changes live and replay behaviour)
- The bot's pivots differed from TradingView's "Pivot Points Standard" (Traditional) by 2 to
  12 points. The formulas were right; the previous session's low and close were not. TradingView's
  daily bar includes the pre-open trade in the low and closes on the exchange's closing price.
- High and low now come from Groww's daily bar (includes the pre-open trade). The close is the
  exchange's previous close from the live quote (cross-checked against `last_price - day_change`),
  else the volume-weighted 1-minute closes of 15:00 to 15:40, else the last 3-minute candle.
  Checked on 15 Oct 2026: R3, R2, R1, P, S1 and S2 equal TradingView's to the displayed 0.1.
- The run banner and `check` print the high, low, close and where the close came from.
- The live run saves each morning's levels to `data/history/<symbol>.levels.json`. Replay, sweep
  and reconcile read them back (and fetch the VWAP version once for days the bot never saw), so a
  replay of a live day uses the same pivots the live run used. Days with no levels fall back to
  the candles. Replays of earlier days use the VWAP close, which is close to, not exactly, the
  exchange's number.
- Results of replays and sweeps will differ from before for the same days. The golden replay test
  is unchanged: it runs on frozen candles without saved levels.

### Changed (Phase 12, behaviour-preserving: the golden 54-day replay is unchanged)
- Golden replay test (`tests/golden`): the 54-session replay, 212 trades, is frozen as a file.
- `paper` depends on a `PositionRepository` port instead of SQLite; the storage/paper import
  cycle and its `ignore_imports` exceptions are gone.
- `cli.py` only parses and prints; the work moved to `app/` services (replay, forward test,
  health) that take their collaborators as parameters. `runtime/alerts.py` owns every alert.
- Error taxonomy (`core/errors.py`): each failure family has one reaction (retry, reject the
  signal, stop, flatten). The runner stops on safety or configuration errors instead of retrying.
- Positions record the strategy hash (`config/fingerprint.py`); the run banner prints it.
- Structured JSON event log with a run id (`logs/orb-bot-<day>.jsonl`) next to the text log.
- Coverage gate raised from 85% to 92%; test fakes shared in `tests/runtime_support.py`.

## [0.9.0] - 2026-10-16

First tagged version: the paper-trading bot, ready for the forward test. **Paper only; no order
code exists.**

### Added
- Data layer and indicators: Groww REST adapter (read-only whitelist, TOTP login, token cache),
  futures contract selection, opening range, Traditional pivots, swings, zones.
- Setups: ORB, traps, Case 1/2 follow-ups, additional whipsaws, consolidation breakout,
  2LL/3LL/2HH/3HH, fake break, trending-day label, pivot (R2/S2) breakout.
- Signal engine: stops (35-point hard stop, level-distance sizing), targets, zone filter, arbiter.
- Option layer: CE/PE by delta, delta-converted stop and targets, lots from the 1% budget.
- Paper engine: exits, partial booking, charges, SQLite with idempotent restart.
- Live runtime: REST polling, catch-up, tick polling, watchdog, heartbeat, Telegram (optional),
  CLI (`run`, `replay`, `sweep`, `report`, `reconcile`, `status`, `summary`, `check`).
- Validation tooling: multi-day replay, statistics, sanity checks, config sweeps, live-versus-
  replay reconciliation, forward-test scripts.
- Delivery baseline (Phase 11): pinned lock files, CI, pre-commit, architecture rules
  (import-linter), coverage gate, developer tasks, contributing guide.

### Fixed
- `targets.move_sl_to_entry_after_t1` is now honoured (it was read from config but ignored).

### Known limits
- Replay uses synthetic option prices; the replay shows no edge distinguishable from zero and
  one option point of slippage per fill makes it a loss (`intraday-setup.md`, section 10, item 13).
- Two package cycles (`storage` and `paper`) are tolerated debt, tracked in `pyproject.toml`.
