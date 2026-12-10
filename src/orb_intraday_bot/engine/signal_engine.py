"""Signal engine: turns candidate signals into planned trades, or says why not.

Per candle, for each candidate signal (from `SetupDetector`):

1. one trade per sign: skipped if its `sign_id` was already traded (a blocked signal does not use
   up its sign, so the standard trigger of the same sign can still come later)
2. zone filter from the session OR location (bullish: no shorts; bearish: no longs)
3. stop plan and target plan (T1/T2 from entry price vs R1/S1; rejects with no room)
4. arbitration among the survivors, highest priority first:
   - a lower-priority signal in the opposite direction on the same candle is dropped
   - an open position in the opposite direction blocks a new trade (unless allowed by config)
   - maximum open positions, trades per day, and 2LL/3LL/2HH/3HH trades per day

Every candidate ends up either in `accepted` (a `PlannedTrade`) or in `rejected` (with the stage
and reason), so the per-candle report can say what was blocked and why.

The engine is per day. It does no I/O and has no clock. Option selection, delta pricing and lot
sizing happen after this (Phase 6), and the paper engine opens the position (Phase 7).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from orb_intraday_bot.config.settings import StrategyConfig
from orb_intraday_bot.core.models import Candle, Direction, Zone
from orb_intraday_bot.core.signals import Setup, SetupSignal
from orb_intraday_bot.engine.zone_filter import zone_block_reason
from orb_intraday_bot.indicators.pivots import Pivots
from orb_intraday_bot.indicators.zones import classify_zone, classify_zone_from_or
from orb_intraday_bot.risk.sizing import risk_budget_inr
from orb_intraday_bot.risk.stops import PlanError, StopPlan, plan_stop
from orb_intraday_bot.risk.targets import TargetPlan, plan_targets


@dataclass(frozen=True, slots=True)
class PlannedTrade:
    signal: SetupSignal
    zone: Zone                    # session OR zone (direction filter / card context)
    stop: StopPlan
    targets: TargetPlan
    risk_budget_inr: float
    target_zone: Zone | None = None  # entry vs R1/S1; drives T1/T2 (None → same as zone)


@dataclass(frozen=True, slots=True)
class Rejection:
    signal: SetupSignal
    stage: str       # "duplicate", "zone", "plan", "arbiter"
    reason: str


@dataclass(slots=True)
class EngineResult:
    zone: Zone
    accepted: list[PlannedTrade]
    rejected: list[Rejection]


class SignalEngine:
    def __init__(self, config: StrategyConfig, pivots: Pivots | None) -> None:
        self._cfg = config
        self._pivots = pivots
        self._session_zone: Zone | None = None
        self.taken_signs: set[str] = set()
        self.trades_today = 0
        self.structure_trades_today = 0

    def zone_for(self, orh: float | None = None, orl: float | None = None) -> Zone:
        """Session zone from OR location. Locked once ORH and ORL are both set."""
        if self._pivots is None:
            return Zone.NEUTRAL
        if self._session_zone is not None:
            return self._session_zone
        if orh is None or orl is None:
            return Zone.NEUTRAL
        self._session_zone = classify_zone_from_or(orh, orl, self._pivots)
        return self._session_zone

    def evaluate(
        self,
        candle: Candle,
        signals: Sequence[SetupSignal],
        orh: float | None,
        orl: float | None,
        open_directions: Sequence[Direction] = (),
    ) -> EngineResult:
        _ = candle
        zone = self.zone_for(orh, orl)
        result = EngineResult(zone=zone, accepted=[], rejected=[])
        survivors: list[PlannedTrade] = []
        self._plan(signals, orh, orl, result, survivors)
        self._arbitrate(self._ranked(survivors), open_directions, result, commit=True)
        return result

    def would_accept(
        self,
        candle: Candle,
        signals: Sequence[SetupSignal],
        orh: float | None,
        orl: float | None,
        open_directions: Sequence[Direction] = (),
    ) -> list[SetupSignal]:
        """Signals `evaluate` would accept. Does not use up signs or daily counters."""
        _ = candle
        zone = self.zone_for(orh, orl)
        result = EngineResult(zone=zone, accepted=[], rejected=[])
        survivors: list[PlannedTrade] = []
        self._plan(signals, orh, orl, result, survivors)
        self._arbitrate(self._ranked(survivors), open_directions, result, commit=False)
        return [trade.signal for trade in result.accepted]

    def release(self, trade: PlannedTrade) -> None:
        """Undo the bookkeeping for an accepted trade that could not be opened (for example the
        option plan failed), so its sign and the daily counters are not used up."""
        if trade.signal.sign_id in self.taken_signs:
            self.taken_signs.discard(trade.signal.sign_id)
            self.trades_today = max(0, self.trades_today - 1)
            if trade.signal.setup is Setup.STRUCTURE_WHIPSAW:
                self.structure_trades_today = max(0, self.structure_trades_today - 1)

    # -- helpers -------------------------------------------------------------------------
    def _plan(
        self,
        signals: Sequence[SetupSignal],
        orh: float | None,
        orl: float | None,
        result: EngineResult,
        survivors: list[PlannedTrade],
    ) -> None:
        zone = result.zone
        for sig in signals:
            if sig.sign_id in self.taken_signs:
                result.rejected.append(Rejection(sig, "duplicate", "sign already traded"))
                continue
            reason = zone_block_reason(sig, zone)
            if reason is not None:
                result.rejected.append(Rejection(sig, "zone", reason))
                continue
            try:
                stop = plan_stop(sig, self._cfg.stops)
                # Targets follow price vs R1/S1 at entry (Option A), not the locked OR zone.
                if self._pivots is not None:
                    target_zone = classify_zone(sig.entry_price, self._pivots)
                else:
                    target_zone = Zone.NEUTRAL
                targets = plan_targets(
                    sig, self._pivots, orh, orl, self._cfg.stops,
                    self._cfg.targets.t1_max_distance_points,
                    zone=target_zone,
                    one_r=stop.stop_points,
                )
            except PlanError as exc:
                result.rejected.append(Rejection(sig, "plan", str(exc)))
                continue
            survivors.append(
                PlannedTrade(
                    sig, zone, stop, targets, risk_budget_inr(self._cfg.sizing),
                    target_zone=target_zone,
                )
            )

    def _ranked(self, survivors: list[PlannedTrade]) -> list[PlannedTrade]:
        return sorted(survivors, key=self._priority)

    def _arbitrate(
        self,
        survivors: list[PlannedTrade],
        open_directions: Sequence[Direction],
        result: EngineResult,
        *,
        commit: bool,
    ) -> None:
        open_dirs = list(open_directions)
        trades = self.trades_today
        structure = self.structure_trades_today
        for trade in survivors:
            reason = self._arbiter_block(trade, result.accepted, open_dirs, trades, structure)
            if reason is not None:
                result.rejected.append(Rejection(trade.signal, "arbiter", reason))
                continue
            result.accepted.append(trade)
            trades += 1
            if trade.signal.setup is Setup.STRUCTURE_WHIPSAW:
                structure += 1
            if not commit:
                continue
            self.taken_signs.add(trade.signal.sign_id)
            self.trades_today = trades
            self.structure_trades_today = structure

    def _priority(self, trade: PlannedTrade) -> int:
        order = self._cfg.arbiter.priority
        name = trade.signal.setup.value
        return order.index(name) if name in order else len(order)

    def _arbiter_block(
        self,
        trade: PlannedTrade,
        accepted: list[PlannedTrade],
        open_dirs: list[Direction],
        trades_today: int,
        structure_trades_today: int,
    ) -> str | None:
        arb = self._cfg.arbiter
        sig = trade.signal
        opposite = Direction.SHORT if sig.direction is Direction.LONG else Direction.LONG

        if any(t.signal.direction is opposite for t in accepted):
            return "conflicts with a higher-priority signal on the same candle"
        if not arb.allow_opposite_positions and opposite in open_dirs:
            return f"a {opposite.value} position is open"
        if len(open_dirs) + len(accepted) >= self._cfg.sizing.max_open_positions:
            return f"maximum {self._cfg.sizing.max_open_positions} open positions"
        if trades_today >= arb.max_trades_per_day:
            return f"daily limit of {arb.max_trades_per_day} trades reached"
        if (
            sig.setup is Setup.STRUCTURE_WHIPSAW
            and structure_trades_today >= arb.max_structure_trades_per_day
        ):
            return f"daily limit of {arb.max_structure_trades_per_day} 2LL/3LL/2HH/3HH trades"
        return None
