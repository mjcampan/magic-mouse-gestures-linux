"""Everything that touches the running system: service state, restart, key press.

Kept apart from `settings.py` so the configuration logic stays pure and testable
without a session, a service manager or a display.
"""

from __future__ import annotations

import subprocess

from .dispatch import Dispatcher

UNIT = "mmgest.service"
YDOTOOL_UNIT = "ydotool.service"


def run(argv: list[str], timeout: float = 15.0) -> tuple[int, str]:
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError:
        return 127, f"{argv[0]} not found"
    except subprocess.TimeoutExpired:
        return 124, f"{' '.join(argv)} timed out after {timeout:g}s"
    return result.returncode, (result.stdout + result.stderr).strip()


def service_state(unit: str = UNIT) -> str:
    code, output = run(["systemctl", "--user", "is-active", unit], timeout=5)
    return output.splitlines()[0].strip() if output else ("unknown" if code else "inactive")


def is_enabled(unit: str = UNIT) -> bool:
    code, output = run(["systemctl", "--user", "is-enabled", unit], timeout=5)
    return code == 0 and output.strip() in ("enabled", "static", "alias")


def journal_tail(unit: str = UNIT, lines: int = 15) -> str:
    code, output = run(
        ["journalctl", "--user", "-u", unit, "-n", str(lines), "--no-pager"],
        timeout=5,
    )
    return output


def restart(unit: str = UNIT, attempts: int = 6) -> tuple[bool, str]:
    """Restart the unit and report success only once it is really active."""
    import time

    code, output = run(["systemctl", "--user", "restart", unit])
    if code != 0:
        return False, output or f"restart failed with status {code}"
    for _ in range(attempts):
        state = service_state(unit)
        if state == "active":
            return True, state
        time.sleep(0.5)
    state = service_state(unit)
    detail = journal_tail(unit, 8)
    return False, f"{unit} is {state}. Last log lines:\n{detail}"


def press(keys: str, key_delay_ms: int = 12) -> tuple[bool, str]:
    """Press a key combination through the same dispatcher the daemon uses."""
    messages: list[str] = []
    dispatcher = Dispatcher(
        {"probe": keys}, key_delay_ms=key_delay_ms, dry_run=False, log=messages.append
    )
    ok = dispatcher.fire("probe")
    return ok, "; ".join(messages)
