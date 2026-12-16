"""Configuration loading for the gesture daemon."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .gestures import Tuning

MAGIC_MOUSE_VENDOR = 0x05AC
MAGIC_MOUSE_PRODUCT = 0x030D
# Apple Magic Mice are identified by Apple's USB vendor id (0x05ac) or, over
# Bluetooth, by Apple's Bluetooth SIG company id (0x004c), e.g. Magic Mouse 2
# is 004c:0269. Any of them is accepted unless config pins vendor/product.
MAGIC_MOUSE_VENDORS = (MAGIC_MOUSE_VENDOR, 0x004C)

# An action name is what the engine can emit: a double or triple tap with any
# finger count, or a swipe with any finger count in one of four directions.
# Finger counts are therefore rebindable: raise swipe_min_fingers and bind
# swipe_4_left, or bind double_tap_3 for a three-finger double tap.
ACTION_NAME = re.compile(
    r"^(?:(?:double|triple)_tap_(?:[1-9]|10)"
    r"|swipe_(?:[1-9]|10)_(?:left|right|up|down))$"
)
KEY_TOKEN = re.compile(r"^\d+:[01]$")

# Accepted range for every recognition threshold. Shared by the daemon (which
# refuses to start with a value outside it) and by the configurator (which greys
# out impossible values), so both agree by construction.
TUNING_RANGES: dict[str, tuple[float, float]] = {
    "tap_max_ms": (40.0, 600.0),
    "tap_max_travel": (0.005, 0.2),
    "double_tap_gap_ms": (100.0, 1200.0),
    "tap_group_ms": (10.0, 300.0),
    "contact_timeout_ms": (300.0, 30000.0),
    "swipe_min_fingers": (2.0, 6.0),
    "swipe_threshold": (0.02, 0.6),
    "swipe_axis_ratio": (1.0, 4.0),
    "swipe_arm_window_ms": (20.0, 600.0),
}
KEY_DELAY_RANGE = (0, 200)


def check_ranges(tuning: "Tuning", key_delay_ms: int, source: object = "config") -> None:
    """Raise ValueError naming the key when a value is outside its accepted range."""
    for name, (low, high) in TUNING_RANGES.items():
        value = float(getattr(tuning, name))
        if not low <= value <= high:
            raise ValueError(
                f"{name} = {value:g} is outside {low:g}..{high:g} in {source}"
            )
    if not KEY_DELAY_RANGE[0] <= key_delay_ms <= KEY_DELAY_RANGE[1]:
        raise ValueError(
            f"key_delay_ms = {key_delay_ms} is outside "
            f"{KEY_DELAY_RANGE[0]}..{KEY_DELAY_RANGE[1]} in {source}"
        )

# ydotool takes raw Linux input-event codes, not key names.
DEFAULT_ACTIONS: dict[str, str] = {
    # Super -> GNOME overview
    "double_tap_1": "125:1 125:0",
    # Super+A -> application grid
    "double_tap_2": "125:1 30:1 30:0 125:0",
    # Super+Page_Up -> previous workspace
    "swipe_3_right": "125:1 104:1 104:0 125:0",
    # Super+Page_Down -> next workspace
    "swipe_3_left": "125:1 109:1 109:0 125:0",
    # Recognised but deliberately unbound: a stray third contact during a
    # two-finger scroll can produce a vertical swipe, and binding it to
    # Super+D ("show desktop") made an accidental scroll change the desktop.
    "swipe_3_up": "",
    "swipe_3_down": "",
}


def bound_triple_taps(actions: dict[str, str]) -> frozenset[int]:
    """Finger counts with a non-empty triple_tap binding.

    The engine only waits for a third tap on these finger counts, so every
    existing double tap keeps firing the moment the second tap lifts.
    """
    counts: set[int] = set()
    for name, spec in actions.items():
        match = re.fullmatch(r"triple_tap_(\d+)", name)
        if match and str(spec).strip():
            counts.add(int(match.group(1)))
    return frozenset(counts)


@dataclass(frozen=True)
class Config:
    """Device identity, recognition thresholds and gesture-to-keys mapping.

    ``vendor``/``product`` are optional: when both are None every Apple Magic
    Mouse is accepted. Setting either one pins the match to that model.
    """

    vendor: int | None = None
    product: int | None = None
    key_delay_ms: int = 12
    tuning: Tuning = field(default_factory=Tuning)
    actions: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ACTIONS))

    @property
    def explicit_device(self) -> bool:
        return self.vendor is not None or self.product is not None

    def matches_device(
        self, vendor: int, product: int, multitouch: bool = True, pointer: bool = True
    ) -> bool:
        """True when an input node is the mouse this configuration accepts.

        With an explicit override only the configured vendor/product match. By
        default any Apple Magic Mouse matches: Apple vendor id, protocol-B =
        multitouch and pointer (relative) axes, so Apple keyboards and trackpads
        are excluded.
        """
        if self.vendor is not None and vendor != self.vendor:
            return False
        if self.product is not None and product != self.product:
            return False
        if self.explicit_device:
            return True
        return vendor in MAGIC_MOUSE_VENDORS and multitouch and pointer

    def action_for(self, kind: str) -> str | None:
        """Keys bound to a gesture name, or None when it is not configured."""
        return self.actions.get(kind)

    @property
    def triple_tap_counts(self) -> frozenset[int]:
        """Finger counts with a bound triple tap; see bound_triple_taps."""
        return bound_triple_taps(self.actions)

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        if path is None or not Path(path).exists():
            return cls()
        with open(path, "rb") as handle:
            raw = tomllib.load(handle)

        device = raw.get("device", {})
        tuning = raw.get("tuning", {})
        actions = raw.get("actions", {})

        for name, keys in actions.items():
            if not ACTION_NAME.match(name):
                raise ValueError(
                    f"invalid action name in {path}: {name!r}; expected "
                    f"double_tap_<fingers>, triple_tap_<fingers> or "
                    f"swipe_<fingers>_<left|right|up|down>, "
                    f"for example double_tap_2 or swipe_4_left"
                )
            spec = str(keys).strip()
            if spec and not all(KEY_TOKEN.match(t) for t in spec.split()):
                raise ValueError(
                    f"invalid keys for {name} in {path}: {spec!r}; expected "
                    f"space-separated <keycode>:<1|0> pairs, for example "
                    f'"125:1 125:0"'
                )

        key_delay_ms = int(device.get("key_delay_ms", 12))
        vendor = device.get("vendor")
        product = device.get("product")
        result = cls(
            vendor=int(vendor) if vendor is not None else None,
            product=int(product) if product is not None else None,
            key_delay_ms=key_delay_ms,
            tuning=Tuning(
                tap_max_ms=float(tuning.get("tap_max_ms", Tuning.tap_max_ms)),
                tap_max_travel=float(tuning.get("tap_max_travel", Tuning.tap_max_travel)),
                double_tap_gap_ms=float(
                    tuning.get("double_tap_gap_ms", Tuning.double_tap_gap_ms)
                ),
                swipe_min_fingers=int(
                    tuning.get("swipe_min_fingers", Tuning.swipe_min_fingers)
                ),
                swipe_threshold=float(
                    tuning.get("swipe_threshold", Tuning.swipe_threshold)
                ),
                swipe_axis_ratio=float(
                    tuning.get("swipe_axis_ratio", Tuning.swipe_axis_ratio)
                ),
            ),
            actions={**DEFAULT_ACTIONS, **{k: str(v) for k, v in actions.items()}},
        )
        check_ranges(result.tuning, result.key_delay_ms, path)
        return result
