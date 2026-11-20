"""Windows service status and start for OrbBot (used by OrbBotWatch after /shutdown)."""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Callable
from typing import Final

log = logging.getLogger("orb.service")

ORB_BOT_SERVICE: Final = "OrbBot"

IsRunningFunc = Callable[[str], bool]
StartFunc = Callable[[str], tuple[bool, str]]


def _run(args: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        args,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def is_service_running(name: str = ORB_BOT_SERVICE) -> bool:
    """True when `sc.exe query` reports the service STATE as RUNNING."""
    try:
        result = _run(["sc.exe", "query", name])
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("sc query %s failed: %s", name, type(exc).__name__)
        return False
    text = f"{result.stdout}\n{result.stderr}".upper()
    # STATE line looks like: STATE              : 4  RUNNING
    return any("STATE" in line and "RUNNING" in line for line in text.splitlines())


def start_service(name: str = ORB_BOT_SERVICE) -> tuple[bool, str]:
    """Start the Windows service. Returns (ok, operator message)."""
    if is_service_running(name):
        return True, f"{name} is already running."

    # sc.exe is always present; nssm may be on PATH from the install.
    attempts: list[list[str]] = [["sc.exe", "start", name]]
    nssm = shutil.which("nssm") or shutil.which("nssm.exe")
    if nssm:
        attempts.append([nssm, "start", name])

    errors: list[str] = []
    for args in attempts:
        try:
            result = _run(args)
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{args[0]}: {type(exc).__name__}")
            continue
        out = (result.stdout or result.stderr or "").strip() or f"exit {result.returncode}"
        if result.returncode == 0 or is_service_running(name):
            return True, f"Starting {name}. {out}".strip()
        # 1056 = already starting/running on some Windows builds
        if "1056" in out or "already been started" in out.lower():
            return True, f"{name} is already running."
        errors.append(f"{' '.join(args)}: {out}")

    return False, f"Could not start {name}. " + "; ".join(errors)
