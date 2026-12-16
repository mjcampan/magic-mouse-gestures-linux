"""Pure gesture recognizer for the Apple Magic Mouse touch surface.

The kernel driver (`hid_magicmouse`) already translates one finger into pointer
motion and two fingers into a scroll wheel; libinput/Mutter classify the device as
a plain mouse and never emit gesture events. This module therefore recognises, in
userspace, only the gestures the driver does not produce.

Coordinates are normalized to 0..1 over the touch surface, with Y growing
downwards (evdev convention), so thresholds do not depend on the absolute ranges
the device happens to report.

Two rules keep normal mouse use free of false gestures:

* taps are classified per contact, not per touch sequence, and contacts that lift
  together are grouped, so a resting finger or a finger that lands a moment later
  cannot turn a one-finger tap into a two-finger tap;
* a swipe must start with its fingers (they all land within
  ``swipe_arm_window_ms``), must still have ``swipe_min_fingers`` down when it
  crosses the threshold, and fires at most once per touch sequence. A two-finger
  scroll that a third finger brushes therefore never becomes a swipe.

Taps chain by finger count: two taps emit ``double_tap_<fingers>``, three emit
``triple_tap_<fingers>``. To keep double taps instant, the engine only waits for a
possible third tap on the finger counts the user actually bound a ``triple_tap``
for; for those the double tap is emitted when the gap window expires without a
third tap, which the reader drives with :meth:`GestureEngine.tick`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

DOWN = "down"
MOVE = "move"
UP = "up"


class TouchEvent(NamedTuple):
    """One normalized touch event: kind, slot, x, y and kernel timestamp."""

    kind: str
    slot: int
    x: float
    y: float
    t: float


class Gesture(NamedTuple):
    """A recognised gesture; `kind` is also the action name in the config."""

    kind: str
    fingers: int


@dataclass(frozen=True)
class Tuning:
    """Recognition thresholds, in normalized surface units and milliseconds."""

    tap_max_ms: float = 220.0
    tap_max_travel: float = 0.035
    double_tap_gap_ms: float = 400.0
    tap_group_ms: float = 60.0
    swipe_min_fingers: int = 3
    swipe_threshold: float = 0.15
    swipe_axis_ratio: float = 1.4
    swipe_arm_window_ms: float = 120.0
    # The driver reports continuously while a finger is on the surface, so a long
    # silence with contacts still tracked means their UP events were lost (a
    # sleeping Bluetooth mouse, a dropped report). Those contacts would otherwise
    # keep the engine from ever classifying again.
    contact_timeout_ms: float = 2000.0


class _Finger:
    """Position, travel and birth time of one contact."""

    __slots__ = ("x0", "y0", "x", "y", "start_t", "travel")

    def __init__(self, x: float, y: float, start_t: float) -> None:
        self.x0 = self.x = x
        self.y0 = self.y = y
        self.start_t = start_t
        self.travel = 0.0

    def update(self, x: float, y: float) -> None:
        self.x = x
        self.y = y
        distance = math.hypot(x - self.x0, y - self.y0)
        if distance > self.travel:
            self.travel = distance


class GestureEngine:
    """Stateful recognizer fed with TouchEvents; returns gestures per event."""

    def __init__(self, tuning: Tuning | None = None,
                 triple_taps: frozenset[int] | set[int] = frozenset()) -> None:
        self.tuning = tuning or Tuning()
        # Finger counts with a bound triple_tap: only those wait for a third tap.
        self.triple_taps = frozenset(triple_taps)
        self._fingers: dict[int, _Finger] = {}
        self._sequence_start: float | None = None
        self._swipe_armed = False
        self._swipe_fired = False
        self._swipe_origin = (0.0, 0.0)
        self._pending: list[tuple[_Finger, float]] = []
        self._pending_end = 0.0
        # (finger count, end time of the last tap, taps chained so far)
        self._chain: tuple[int, float, int] | None = None
        self._tainted = False
        self._last_event_t: float | None = None
        self.stale_resets = 0
        self._out: list[Gesture] = []

    def reset(self) -> None:
        """Forget every contact and pending state (used after a device reconnect)."""
        self._fingers.clear()
        self._sequence_start = None
        self._swipe_armed = False
        self._swipe_fired = False
        self._pending = []
        self._chain = None
        self._tainted = False

    def tick(self, now: float) -> list[Gesture]:
        """Expire a chained tap whose gap window passed without another tap."""
        return self._flush_expired(now)

    def feed(self, event: TouchEvent) -> list[Gesture]:
        self._out = []
        # A deferred double tap is emitted before the stale-contact reset path, so
        # the reset discards contacts, never the gesture already earned.
        self._out.extend(self._flush_expired(event.t))
        if self._fingers and self._last_event_t is not None:
            silence_ms = (event.t - self._last_event_t) * 1000.0
            if silence_ms > self.tuning.contact_timeout_ms:
                self.reset()
                self.stale_resets += 1
        self._last_event_t = event.t
        if event.kind == DOWN:
            self._on_down(event)
        elif event.kind == MOVE:
            self._on_move(event)
        elif event.kind == UP:
            self._on_up(event)
        out, self._out = self._out, []
        return out

    # -- contacts ---------------------------------------------------------

    def _on_down(self, event: TouchEvent) -> None:
        if not self._fingers:
            self._sequence_start = event.t
            self._swipe_armed = False
            self._swipe_fired = False
            self._tainted = False
        self._fingers[event.slot] = _Finger(event.x, event.y, event.t)
        self._maybe_arm_swipe(event.t)

    def _on_move(self, event: TouchEvent) -> None:
        finger = self._fingers.get(event.slot)
        if finger is None:
            return
        finger.update(event.x, event.y)
        if not self._swipe_armed or self._swipe_fired:
            return
        if len(self._fingers) < self.tuning.swipe_min_fingers:
            return
        centre_x, centre_y = self._centroid()
        dx = centre_x - self._swipe_origin[0]
        dy = centre_y - self._swipe_origin[1]
        tuning = self.tuning
        if (
            abs(dx) >= tuning.swipe_threshold
            and abs(dx) >= abs(dy) * tuning.swipe_axis_ratio
        ):
            direction = "left" if dx < 0 else "right"
        elif (
            abs(dy) >= tuning.swipe_threshold
            and abs(dy) >= abs(dx) * tuning.swipe_axis_ratio
        ):
            direction = "up" if dy < 0 else "down"
        else:
            return
        self._swipe_fired = True
        fingers = len(self._fingers)
        self._out.append(Gesture(f"swipe_{fingers}_{direction}", fingers))

    def _on_up(self, event: TouchEvent) -> None:
        finger = self._fingers.pop(event.slot, None)
        if finger is None:
            return
        finger.update(event.x, event.y)
        if not self._fingers:
            self._sequence_start = None
        if self._is_tap(finger, event.t):
            self._add_tap(finger, event.t)
        elif (event.t - finger.start_t) * 1000.0 <= self.tuning.tap_max_ms:
            # A short contact that travelled too far means the fingers moved, not
            # tapped; dropping the pending group keeps a scroll flick from
            # becoming a double tap.
            self._tainted = True
            self._pending = []
        if not self._fingers and self._pending:
            self._finalize_taps()

    # -- swipes -----------------------------------------------------------

    def _maybe_arm_swipe(self, now: float) -> None:
        if self._swipe_armed or len(self._fingers) < self.tuning.swipe_min_fingers:
            return
        if self._sequence_start is None:
            return
        age_ms = (now - self._sequence_start) * 1000.0
        if age_ms > self.tuning.swipe_arm_window_ms:
            return
        self._swipe_armed = True
        self._swipe_origin = self._centroid()

    def _centroid(self) -> tuple[float, float]:
        if not self._fingers:
            return (0.0, 0.0)
        total_x = sum(f.x for f in self._fingers.values())
        total_y = sum(f.y for f in self._fingers.values())
        count = len(self._fingers)
        return (total_x / count, total_y / count)

    # -- taps -------------------------------------------------------------

    def _is_tap(self, finger: _Finger, end_t: float) -> bool:
        duration_ms = (end_t - finger.start_t) * 1000.0
        return (
            duration_ms <= self.tuning.tap_max_ms
            and finger.travel <= self.tuning.tap_max_travel
        )

    def _add_tap(self, finger: _Finger, end_t: float) -> None:
        if self._pending:
            overlaps = finger.start_t <= self._pending_end
            separate = (finger.start_t - self._pending_end) * 1000.0 > self.tuning.tap_group_ms
            if not overlaps and separate:
                self._finalize_taps()
        self._pending.append((finger, end_t))
        self._pending_end = max(self._pending_end, end_t) if len(self._pending) > 1 else end_t

    def _finalize_taps(self) -> None:
        group = self._pending
        self._pending = []
        if not group or self._tainted:
            return
        count = len(group)
        start_t = min(finger.start_t for finger, _ in group)
        end_t = max(end for _, end in group)
        chain = self._chain
        if chain is not None:
            fingers, last_end, taps = chain
            gap_ms = (start_t - last_end) * 1000.0
            # The previous tap must be over before this one starts: two fingers of
            # one physical touch that lift apart are one touch, not two taps.
            if (
                fingers == count
                and last_end <= start_t
                and 0.0 <= gap_ms <= self.tuning.double_tap_gap_ms
            ):
                if taps == 2:
                    self._chain = None
                    self._out.append(Gesture(f"triple_tap_{count}", count))
                    return
                if count in self.triple_taps:
                    # Wait for a possible third tap before firing the double.
                    self._chain = (count, end_t, 2)
                    return
                self._chain = None
                self._out.append(Gesture(f"double_tap_{count}", count))
                return
            if taps == 2:
                # The third tap is not a continuation, so the deferred double is due.
                self._out.append(Gesture(f"double_tap_{fingers}", fingers))
        self._chain = (count, end_t, 1)

    def _flush_expired(self, now: float) -> list[Gesture]:
        chain = self._chain
        if chain is None:
            return []
        fingers, last_end, taps = chain
        # Only a deferred double tap owes an emission. A lone first tap is kept
        # until the next tap arrives: a resting finger can hold a tap pending for
        # longer than the gap window while the next tap already started inside it.
        if taps != 2:
            return []
        if (now - last_end) * 1000.0 <= self.tuning.double_tap_gap_ms:
            return []
        # A contact still in progress may become the third tap: its start, not its
        # end, decides whether it landed inside the gap window. A stale contact is
        # about to be reset, so it cannot hold the earned double tap back.
        if not self._contacts_are_stale(now) and self._tap_in_progress(last_end):
            return []
        self._chain = None
        return [Gesture(f"double_tap_{fingers}", fingers)]

    def _contacts_are_stale(self, now: float) -> bool:
        if self._last_event_t is None:
            return False
        return (
            (now - self._last_event_t) * 1000.0
            > self.tuning.contact_timeout_ms
        )

    def _tap_in_progress(self, last_end: float) -> bool:
        """True when a live contact started inside the gap after ``last_end``."""
        live = [finger.start_t for finger, _ in self._pending]
        live.extend(finger.start_t for finger in self._fingers.values())
        return any(
            last_end <= start
            and (start - last_end) * 1000.0 <= self.tuning.double_tap_gap_ms
            for start in live
        )
