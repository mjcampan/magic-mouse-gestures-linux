"""Turn recognised gestures into synthetic key presses through ydotool.

Mutter does not implement the Wayland virtual-keyboard protocol, so the only
compositor-independent way to dispatch on this session is /dev/uinput via
ydotoold. Every action is a space-separated list of Linux input-event codes in
ydotool's `code:pressed` form, for example "125:1 125:0" (Super press/release).
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Callable

Log = Callable[[str], None]


def _silent(_: str) -> None:
    pass


class Dispatcher:
    """Runs the ydotool command bound to a gesture."""

    def __init__(
        self,
        actions: dict[str, str],
        key_delay_ms: int = 12,
        dry_run: bool = False,
        log: Log = _silent,
    ) -> None:
        self.actions = actions
        self.key_delay_ms = key_delay_ms
        self.dry_run = dry_run
        self.log = log
        self._ydotool_missing = False
        self._ydotoold_down = False

    def fire(self, kind: str) -> bool:
        spec = self.actions.get(kind)
        if spec is None:
            self.log(f"no action configured for {kind}")
            return False
        if not spec.strip():
            # Recognised gesture with no binding: stay silent, never run anything.
            return False
        argv = ["ydotool", "key", "-d", str(self.key_delay_ms), *spec.split()]
        if self.dry_run:
            self.log(f"[dry-run] {' '.join(argv)}")
            return True
        if shutil.which("ydotool") is None:
            if not self._ydotool_missing:
                self._ydotool_missing = True
                self.log("ydotool is not installed; run ./install.sh")
            return False
        try:
            result = subprocess.run(
                argv, capture_output=True, text=True, timeout=5, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.log(f"ydotool failed for {kind}: {exc}")
            return False
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            self.log(f"ydotool exited {result.returncode} for {kind}: {detail}")
            if "socket" in detail.lower() and not self._ydotoold_down:
                self._ydotoold_down = True
                self.log("ydotoold is not running; enable the ydotool user service")
            return False
        self.log(f"dispatched {kind} -> {spec}")
        return True
