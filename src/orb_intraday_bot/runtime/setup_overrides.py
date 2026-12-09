"""Toggle structure whipsaw from Telegram without a redeploy.

Only `enabled_setups.whipsaw_structure` (2LL/3LL/2HH/3HH). Additional whipsaw is a
follow-up arm, not controlled here. Values go to `data/SETUPS_OVERRIDE.json` so a
restart keeps them. The next candle already sees the change.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from orb_intraday_bot.config.settings import StrategyConfig

log = logging.getLogger("orb.setups")
OVERRIDE_FILE_NAME = "SETUPS_OVERRIDE.json"

_KEY = "whipsaw_structure"
_LABEL = "Structure whipsaw (2LL/3LL/2HH/3HH)"


class SetupControls:
    """Reads and changes structure whipsaw on the live strategy config."""

    def __init__(self, cfg: StrategyConfig, data_dir: Path) -> None:
        self._cfg = cfg
        self._data_dir = data_dir
        self._saved: dict[str, bool] = {}
        self._baseline = self.get()

    def get(self) -> bool:
        return bool(self._cfg.enabled_setups.whipsaw_structure)

    def default(self) -> bool:
        return self._baseline

    def is_set_by_operator(self) -> bool:
        return _KEY in self._saved

    def status_text(self) -> str:
        state = "on" if self.get() else "off"
        note = ""
        if self.is_set_by_operator():
            base = "on" if self.default() else "off"
            note = f" (Telegram; default {base})"
        return (
            f"{_LABEL}: {state}{note}\n"
            "Change with /whipsaw on|off|reset. "
            "Additional whipsaw (ORB/Case/trap follow-up) is not controlled here."
        )

    def set(self, enabled: bool) -> None:
        saved = {**self._saved, _KEY: enabled}
        self._write(saved)
        self._saved = saved
        self._cfg.enabled_setups.whipsaw_structure = enabled

    def reset(self) -> None:
        saved = {k: v for k, v in self._saved.items() if k != _KEY}
        self._write(saved)
        self._saved = saved
        self._cfg.enabled_setups.whipsaw_structure = self._baseline

    def load_saved(self) -> list[str]:
        path = self._data_dir / OVERRIDE_FILE_NAME
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError):
            return [f"{OVERRIDE_FILE_NAME} could not be read; YAML setups are in force."]
        if not isinstance(raw, dict):
            return [f"{OVERRIDE_FILE_NAME} is not valid; YAML setups are in force."]
        problems: list[str] = []
        value = raw.get(_KEY)
        if value is None:
            return problems
        if not isinstance(value, bool):
            return [f"saved {_KEY} ignored: not true/false"]
        self._saved[_KEY] = value
        self._cfg.enabled_setups.whipsaw_structure = value
        return problems

    def startup_notes(self) -> list[str]:
        if _KEY not in self._saved:
            return []
        v = self._saved[_KEY]
        return [
            f"{_LABEL} {'on' if v else 'off'} set by Telegram "
            f"(default {'on' if self._baseline else 'off'})"
        ]

    def _write(self, values: dict[str, bool]) -> None:
        path = self._data_dir / OVERRIDE_FILE_NAME
        try:
            if values:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(values, indent=1) + "\n", encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            raise ValueError(f"Could not save the change ({type(exc).__name__}).") from exc


def parse_on_off(word: str) -> bool | None:
    """True/False for on|off|enable|disable; None when unrecognized."""
    text = (word or "").strip().lower()
    if text in {"on", "enable", "enabled", "true", "1", "yes"}:
        return True
    if text in {"off", "disable", "disabled", "false", "0", "no"}:
        return False
    return None
