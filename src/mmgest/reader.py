"""Read the Magic Mouse touch surface as normalized touch events.

The kernel exposes protocol-B multitouch (ABS_MT_SLOT / ABS_MT_TRACKING_ID /
ABS_MT_POSITION_X/Y) on the same event node that carries pointer motion and
two-finger scrolling. This reader never grabs the device, so the driver keeps
driving the pointer while we observe.
"""

from __future__ import annotations

import select
import time
from typing import Callable

import evdev
from evdev import ecodes

from .config import MAGIC_MOUSE_VENDORS, Config
from .gestures import DOWN, MOVE, UP, Gesture, GestureEngine, TouchEvent

Log = Callable[[str], None]

# How long the reader waits for an event before letting the engine expire a
# pending double tap. Small enough to feel instant, large enough to stay idle.
TICK_TIMEOUT_S = 0.05


def _silent(_: str) -> None:
    pass


class DeviceNotFound(Exception):
    """No input device matched the configured Apple Magic Mouse."""


def _describe(device: evdev.InputDevice) -> str:
    origin = device.phys or device.uniq or "unknown"
    return (
        f"{device.path} {device.name!r} (vendor {device.info.vendor:04x}, "
        f"product {device.info.product:04x}, origin {origin})"
    )


def has_multitouch(device: evdev.InputDevice) -> bool:
    """True when the node reports protocol-B positions (a real touch surface)."""
    codes = device.capabilities(absinfo=False).get(ecodes.EV_ABS, [])
    return (
        ecodes.ABS_MT_POSITION_X in codes and ecodes.ABS_MT_POSITION_Y in codes
    )


def has_pointer(device: evdev.InputDevice) -> bool:
    """True when the node drives a pointer (relative X/Y axes).

    Magic Mice expose REL_X/REL_Y next to the touch surface; a Magic Trackpad
    does not, so this keeps trackpads out of the automatic match.
    """
    codes = device.capabilities(absinfo=False).get(ecodes.EV_REL, [])
    return ecodes.REL_X in codes and ecodes.REL_Y in codes


def _readable_capabilities(device: evdev.InputDevice, check) -> bool:
    try:
        return check(device)
    except OSError:
        return False


def find_device(config: Config) -> evdev.InputDevice:
    """Return the touch node of an accepted Magic Mouse, or raise DeviceNotFound.

    By default any Apple Magic Mouse is accepted (Apple vendor id, multitouch
    surface and pointer axes): 1st gen 05ac:030d, Magic Mouse 2 004c:0269 and
    any other model. When config pins vendor/product, a match without
    multitouch is only used as a fallback, so a sibling node (buttons, consumer
    control) can never shadow the touch surface.
    """
    seen: list[str] = []
    fallback: evdev.InputDevice | None = None
    for path in evdev.list_devices():
        try:
            device = evdev.InputDevice(path)
        except OSError as exc:
            seen.append(f"{path}: unreadable ({exc})")
            continue
        seen.append(_describe(device))
        multitouch = _readable_capabilities(device, has_multitouch)
        pointer = _readable_capabilities(device, has_pointer)
        if not config.matches_device(
            device.info.vendor, device.info.product, multitouch, pointer
        ):
            device.close()
            continue
        if multitouch:
            if fallback is not None:
                fallback.close()
            return device
        if not config.explicit_device:
            device.close()
            continue
        if fallback is None:
            fallback = device
        else:
            device.close()
    if fallback is not None:
        return fallback
    if config.explicit_device:
        vendor_text = f"{config.vendor:04x}" if config.vendor is not None else "*"
        product_text = f"{config.product:04x}" if config.product is not None else "*"
        wanted = f"vendor {vendor_text} product {product_text}"
    else:
        vendors = ", ".join(f"{vendor:04x}" for vendor in MAGIC_MOUSE_VENDORS)
        wanted = f"any Apple Magic Mouse (vendors {vendors}, multitouch, pointer)"
    detail = "; ".join(seen) if seen else "no input devices could be enumerated"
    raise DeviceNotFound(
        f"Magic Mouse not found ({wanted}). Check that it is paired and connected "
        f"(`bluetoothctl connect <mac>`), that the udev rule is installed and that "
        f"your session user can read /dev/input. Devices seen: {detail}"
    )


class _Slot:
    """Per-slot touch state for one finger."""

    __slots__ = ("id", "x", "y", "down")

    def __init__(self) -> None:
        self.id: int | None = None
        self.x: float | None = None
        self.y: float | None = None
        self.down = False


class TouchReader:
    """Translates raw evdev events into TouchEvents and engines gestures."""

    def __init__(
        self,
        device: evdev.InputDevice,
        engine: GestureEngine,
        log: Log = _silent,
        notify: Log = _silent,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.device = device
        self.engine = engine
        self.log = log
        # Lifecycle events worth seeing in the journal without --debug.
        self.notify = notify
        # Kernel event timestamps are not on the monotonic clock: remember their
        # offset on every event so an idle tick can speak the engine's clock.
        self._monotonic = monotonic
        self._clock_offset: float | None = None
        self._slots: dict[int, _Slot] = {}
        self._slot = 0
        self._x_range = self._axis_range(ecodes.ABS_MT_POSITION_X)
        self._y_range = self._axis_range(ecodes.ABS_MT_POSITION_Y)
        self.log(
            f"reading {_describe(device)}; x range {self._x_range}, "
            f"y range {self._y_range}, multitouch={has_multitouch(device)}"
        )

    def _axis_range(self, code: int) -> tuple[int, int]:
        info = self.device.absinfo(code)
        if info is None or info.max <= info.min:
            return (0, 1)
        return (info.min, info.max)

    def _normalize(self, value: int, axis: tuple[int, int]) -> float:
        low, high = axis
        normalized = (value - low) / (high - low)
        return min(1.0, max(0.0, normalized))

    def _state(self, slot: int) -> _Slot:
        state = self._slots.get(slot)
        if state is None:
            state = _Slot()
            self._slots[slot] = state
        return state

    def handle(self, event: evdev.InputEvent) -> list[Gesture]:
        self._clock_offset = event.timestamp() - self._monotonic()
        if event.type == ecodes.EV_ABS:
            return self._handle_abs(event)
        if event.type == ecodes.EV_SYN:
            if event.code == ecodes.SYN_DROPPED:
                # The kernel lost events: every contact we knew about is stale.
                return self._resync(event.timestamp())
            if event.code == ecodes.SYN_REPORT:
                return self._flush(event.timestamp())
        return []

    def _handle_abs(self, event: evdev.InputEvent) -> list[Gesture]:
        if event.code == ecodes.ABS_MT_SLOT:
            self._slot = event.value
            return []
        if event.code == ecodes.ABS_MT_TRACKING_ID:
            state = self._state(self._slot)
            if event.value >= 0:
                released: list[Gesture] = []
                if state.down:
                    # Same slot reused inside one report: close the old contact
                    # first, otherwise it is silently replaced and never lifted.
                    released = self._release(self._slot, state, event.timestamp())
                state.id = event.value
                state.x = None
                state.y = None
                return released
            state.id = None
            return []
        if event.code == ecodes.ABS_MT_POSITION_X:
            self._state(self._slot).x = self._normalize(event.value, self._x_range)
        elif event.code == ecodes.ABS_MT_POSITION_Y:
            self._state(self._slot).y = self._normalize(event.value, self._y_range)
        return []

    def _resync(self, timestamp: float) -> list[Gesture]:
        self.log("SYN_DROPPED: resetting every tracked contact")
        gestures: list[Gesture] = []
        for slot, state in sorted(self._slots.items()):
            gestures.extend(self._release(slot, state, timestamp))
            state.x = None
            state.y = None
            state.id = None
        return gestures

    def _release(self, slot: int, state: _Slot, timestamp: float) -> list[Gesture]:
        if not state.down:
            return []
        state.down = False
        return self._feed(UP, slot, state.x, state.y, timestamp)

    def _flush(self, timestamp: float) -> list[Gesture]:
        gestures: list[Gesture] = []
        for slot, state in sorted(self._slots.items()):
            if state.id is None:
                gestures.extend(self._release(slot, state, timestamp))
                continue
            if state.x is None or state.y is None:
                continue
            kind = MOVE if state.down else DOWN
            state.down = True
            gestures.extend(self._feed(kind, slot, state.x, state.y, timestamp))
        return gestures

    def _feed(
        self, kind: str, slot: int, x: float | None, y: float | None, timestamp: float
    ) -> list[Gesture]:
        event = TouchEvent(kind, slot, x if x is not None else 0.0,
                           y if y is not None else 0.0, timestamp)
        self.log(
            f"touch {kind:<4} slot={slot} x={event.x:.3f} y={event.y:.3f} "
            f"t={event.t:.3f}"
        )
        before = self.engine.stale_resets
        gestures = self.engine.feed(event)
        if self.engine.stale_resets != before:
            self.notify(
                "mmgest: cleared stale contacts after a silent gap "
                "(a finger UP was lost)"
            )
        return gestures

    def _tick(self) -> list[Gesture]:
        """Let the engine expire a pending double tap while the mouse is idle."""
        if self._clock_offset is None:
            return []
        return self.engine.tick(self._monotonic() + self._clock_offset)

    def _dispatch(self, gestures: list[Gesture],
                  on_gesture: Callable[[Gesture], None]) -> None:
        for gesture in gestures:
            self.log(f"gesture {gesture.kind} (fingers {gesture.fingers})")
            on_gesture(gesture)

    def run(self, on_gesture: Callable[[Gesture], None]) -> None:
        """Block, reading events. Raises OSError when the device disappears."""
        while True:
            try:
                readable, _, _ = select.select(
                    [self.device.fd], [], [], TICK_TIMEOUT_S
                )
            except (OSError, ValueError) as exc:
                raise OSError(f"device closed while waiting for events: {exc}")
            if not readable:
                self._dispatch(self._tick(), on_gesture)
                continue
            # python-evdev returns a generator over every pending event, and
            # raises BlockingIOError only while iterating it with nothing left.
            try:
                for event in self.device.read():
                    self._dispatch(self.handle(event), on_gesture)
            except BlockingIOError:
                continue
