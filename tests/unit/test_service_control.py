"""Windows service helpers used by OrbBotWatch for /start service."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from orb_intraday_bot.app import service_control as sc


def test_is_service_running_reads_state_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sc,
        "_run",
        lambda args, timeout=20.0: SimpleNamespace(
            stdout="SERVICE_NAME: OrbBot\nSTATE              : 4  RUNNING\n",
            stderr="",
        ),
    )
    assert sc.is_service_running("OrbBot") is True

    monkeypatch.setattr(
        sc,
        "_run",
        lambda args, timeout=20.0: SimpleNamespace(
            stdout="SERVICE_NAME: OrbBot\nSTATE              : 1  STOPPED\n",
            stderr="",
        ),
    )
    assert sc.is_service_running("OrbBot") is False


def test_start_service_short_circuits_when_already_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sc, "is_service_running", lambda _name="OrbBot": True)
    ok, message = sc.start_service("OrbBot")
    assert ok and "already running" in message


def test_start_service_uses_sc_start(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    monkeypatch.setattr(sc, "is_service_running", lambda _name="OrbBot": False)
    monkeypatch.setattr(sc.shutil, "which", lambda _n: None)

    def run(args: list[str], timeout: float = 20.0) -> SimpleNamespace:  # noqa: ARG001
        calls.append(list(args))
        return SimpleNamespace(returncode=0, stdout="SERVICE_NAME: OrbBot", stderr="")

    monkeypatch.setattr(sc, "_run", run)
    ok, message = sc.start_service("OrbBot")
    assert ok
    assert calls[0][:3] == ["sc.exe", "start", "OrbBot"]
    assert "Starting OrbBot" in message
