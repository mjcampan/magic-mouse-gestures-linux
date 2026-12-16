"""Behaviour tests for the gesture state machine (specs S2-S5).

The engine is pure: it consumes normalized touch events and returns gestures, so
every rule can be pinned without hardware. Coordinates are normalized 0..1 over the
touch surface, with Y growing downwards (evdev convention).
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest.gestures import DOWN, MOVE, UP, GestureEngine, TouchEvent, Tuning  # noqa: E402


def ev(kind, slot, x, y, t):
    return TouchEvent(kind, slot, x, y, t)


def tap(n_fingers, t0, hold=0.08, stagger=0.02, x=0.5, y=0.5):
    """Events for an n-finger tap: fingers land staggered, all lift together."""
    events = []
    for slot in range(n_fingers):
        events.append(ev(DOWN, slot, x, y, t0 + slot * stagger))
    end = t0 + (n_fingers - 1) * stagger + hold
    for slot in range(n_fingers):
        events.append(ev(UP, slot, x, y, end))
    return events, end


def swipe(n_fingers, t0, dx=0.0, dy=0.0, steps=6, dt=0.012, x0=0.5, y0=0.5, hold=0.02):
    """Events for an n-finger swipe moving (dx, dy) in normalized units."""
    events = []
    for slot in range(n_fingers):
        events.append(ev(DOWN, slot, x0, y0, t0 + slot * 0.005))
    start = t0 + n_fingers * 0.005 + hold
    for step in range(1, steps + 1):
        x = x0 + dx * step / steps
        y = y0 + dy * step / steps
        t = start + step * dt
        for slot in range(n_fingers):
            events.append(ev(MOVE, slot, x, y, t))
    end = start + steps * dt + dt
    for slot in range(n_fingers):
        events.append(ev(UP, slot, x0 + dx, y0 + dy, end))
    return events, end


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.engine = GestureEngine(Tuning())
        self.gestures = []

    def feed(self, events):
        for kind, slot, x, y, t in events:
            self.gestures.extend(self.engine.feed(ev(kind, slot, x, y, t)))
        return [g.kind for g in self.gestures]

    def kinds(self):
        return [g.kind for g in self.gestures]


class DoubleTapTest(EngineTest):
    def test_double_tap_one_finger_opens_overview(self):
        events, end = tap(1, 0.0)
        second, _ = tap(1, end + 0.25)
        self.assertEqual(self.feed(events + second), ["double_tap_1"])

    def test_single_tap_emits_nothing(self):
        events, _ = tap(1, 0.0)
        self.assertEqual(self.feed(events), [])

    def test_double_tap_two_fingers_opens_app_grid(self):
        events, end = tap(2, 0.0)
        second, _ = tap(2, end + 0.25)
        self.assertEqual(self.feed(events + second), ["double_tap_2"])

    def test_taps_too_far_apart_do_not_double(self):
        events, end = tap(1, 0.0)
        second, _ = tap(1, end + 0.9)
        self.assertEqual(self.feed(events + second), [])

    def test_mixed_finger_counts_do_not_double(self):
        one, end = tap(1, 0.0)
        two, _ = tap(2, end + 0.2)
        self.assertEqual(self.feed(one + two), [])

    def test_long_press_is_not_a_tap(self):
        events, end = tap(1, 0.0, hold=0.6)
        second, _ = tap(1, end + 0.2)
        self.assertEqual(self.feed(events + second), [])

    def test_three_finger_double_tap_is_reported_but_unbound(self):
        events, end = tap(3, 0.0)
        second, _ = tap(3, end + 0.25)
        self.assertEqual(self.feed(events + second), ["double_tap_3"])


class TripleTapTest(EngineTest):
    """S4-S5: a third tap chains into triple_tap, only for bound finger counts."""

    def setUp(self):
        self.engine = GestureEngine(Tuning(), triple_taps={1})
        self.gestures = []

    def three_taps(self, fingers=1, gap=0.25):
        first, end1 = tap(fingers, 0.0)
        second, end2 = tap(fingers, end1 + gap)
        third, end3 = tap(fingers, end2 + gap)
        return first + second + third, (end1, end2, end3)

    def test_three_taps_emit_triple_tap_without_the_double_tap(self):
        events, _ = self.three_taps()
        self.assertEqual(self.feed(events), ["triple_tap_1"])

    def test_a_third_tap_inside_the_window_never_fires_the_double_tap(self):
        events, _ = self.three_taps()
        self.feed(events)
        self.assertEqual(self.kinds(), ["triple_tap_1"])

    def test_the_double_tap_fires_when_the_window_expires_without_a_third_tap(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        self.assertEqual(self.feed(first + second), [])
        self.assertEqual(
            [g.kind for g in self.engine.tick(end2 + (Tuning().double_tap_gap_ms / 1000.0) + 0.02)],
            ["double_tap_1"],
        )
        self.assertEqual([g.kind for g in self.engine.tick(end2 + 5.0)], [])

    def test_the_double_tap_stays_pending_inside_the_window(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        self.feed(first + second)
        self.assertEqual([g.kind for g in self.engine.tick(end2 + 0.1)], [])

    def test_a_late_third_tap_does_not_complete_a_triple_tap(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        late, _ = tap(1, end2 + 0.9)
        self.feed(first + second)
        self.assertEqual(self.feed(late), ["double_tap_1"])

    def test_an_unbound_finger_count_keeps_the_immediate_double_tap(self):
        engine = GestureEngine(Tuning(), triple_taps={2})
        found = []
        first, end1 = tap(1, 0.0)
        second, _ = tap(1, end1 + 0.25)
        for kind, slot, x, y, t in first + second:
            found.extend(g.kind for g in engine.feed(ev(kind, slot, x, y, t)))
        self.assertEqual(found, ["double_tap_1"])

    def test_a_different_finger_count_ends_the_pending_double_tap(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        other, _ = tap(2, end2 + 0.25)
        self.assertEqual(self.feed(first + second), [])
        self.assertEqual(self.feed(other), ["double_tap_1"])

    def test_a_third_tap_of_another_finger_count_is_not_a_triple_tap(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(2, end1 + 0.25)
        third, _ = tap(1, end2 + 0.25)
        self.feed(first + second + third)
        self.assertEqual([g.kind for g in self.engine.tick(10.0)], [])

    def test_a_third_tap_exactly_at_the_gap_boundary_chains_the_triple_tap(self):
        # Dyadic timestamps: the gap from the second tap end is exactly 250 ms.
        tuning = Tuning(double_tap_gap_ms=250.0)
        engine = GestureEngine(tuning, triple_taps={1})
        first, end1 = tap(1, 0.0, hold=0.0625)
        second, end2 = tap(1, end1 + 0.25, hold=0.0625)
        boundary = end2 + tuning.double_tap_gap_ms / 1000.0
        third, _ = tap(1, boundary, hold=0.0625)
        found = []
        for kind, slot, x, y, t in first + second + third:
            found.extend(g.kind for g in engine.feed(ev(kind, slot, x, y, t)))
        self.assertEqual(found, ["triple_tap_1"])

    def test_a_third_tap_just_past_the_gap_emits_the_deferred_double_tap(self):
        tuning = Tuning(double_tap_gap_ms=250.0)
        engine = GestureEngine(tuning, triple_taps={1})
        first, end1 = tap(1, 0.0, hold=0.0625)
        second, end2 = tap(1, end1 + 0.25, hold=0.0625)
        late = end2 + tuning.double_tap_gap_ms / 1000.0 + 0.001
        third, _ = tap(1, late, hold=0.0625)
        found = []
        for kind, slot, x, y, t in first + second + third:
            found.extend(g.kind for g in engine.feed(ev(kind, slot, x, y, t)))
        self.assertEqual(found, ["double_tap_1"])

    def test_a_third_tap_that_lifts_after_the_window_still_completes_the_triple(self):
        # Independent verification of S4/S5: the third tap starts inside the gap
        # window and lifts after it, so the chain must wait for its lift instead of
        # expiring into double_tap_1.
        first, end1 = tap(1, 0.0, hold=0.15)
        second, end2 = tap(1, end1 + 0.25, hold=0.15)
        third, _ = tap(1, end2 + 0.30, hold=0.15)
        self.assertEqual(self.feed(first + second + third), ["triple_tap_1"])

    def test_a_third_tap_held_past_the_window_keeps_the_double_tap_pending(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        third, _ = tap(1, end2 + 0.30, hold=0.15)
        self.assertEqual(self.feed(first + second), [])
        self.assertEqual(self.feed(third[:1]), [])
        self.assertEqual(
            [g.kind for g in self.engine.tick(end2 + 0.42 + 0.4)], []
        )
        self.assertEqual(self.feed(third[1:]), ["triple_tap_1"])

    def test_a_third_tap_held_into_a_stale_gap_cannot_hold_the_double_back(self):
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        held, _ = tap(1, end2 + 0.30, hold=3.0)
        self.assertEqual(self.feed(first + second + held), ["double_tap_1"])

    def test_the_deferred_double_tap_survives_a_stale_contact_reset(self):
        # S8: a contact lands and its UP is lost, so the next event arrives after
        # contact_timeout_ms and resets the stale contacts. The double tap already
        # earned must still be emitted, not discarded with the contacts.
        first, end1 = tap(1, 0.0)
        second, end2 = tap(1, end1 + 0.25)
        stale_down = [ev(DOWN, 0, 0.5, 0.5, end2 + 0.1)]
        stale_up = [ev(UP, 0, 0.5, 0.5, end2 + 0.1 + 3.0)]
        self.assertEqual(self.feed(first + second + stale_down + stale_up),
                         ["double_tap_1"])


class SwipeTest(EngineTest):
    def test_three_finger_swipe_left_goes_to_next_workspace(self):
        events, _ = swipe(3, 0.0, dx=-0.35)
        self.assertEqual(self.feed(events), ["swipe_3_left"])

    def test_three_finger_swipe_right_goes_to_previous_workspace(self):
        events, _ = swipe(3, 0.0, dx=0.35)
        self.assertEqual(self.feed(events), ["swipe_3_right"])

    def test_vertical_three_finger_swipes_are_recognised(self):
        up, _ = swipe(3, 0.0, dy=-0.35)
        self.assertEqual(self.feed(up), ["swipe_3_up"])
        self.gestures.clear()
        down, _ = swipe(3, 0.5, dy=0.35)
        self.assertEqual(self.feed(down), ["swipe_3_down"])

    def test_two_finger_swipe_works_when_min_fingers_is_lowered(self):
        engine = GestureEngine(Tuning(swipe_min_fingers=2))
        events, _ = swipe(2, 0.0, dx=-0.4)
        found = []
        for kind, slot, x, y, t in events:
            found.extend(g.kind for g in engine.feed(ev(kind, slot, x, y, t)))
        self.assertEqual(found, ["swipe_2_left"])

    def test_two_finger_swipe_is_ignored(self):
        events, _ = swipe(2, 0.0, dx=-0.4)
        self.assertEqual(self.feed(events), [])

    def test_swipe_fires_only_once_per_sequence(self):
        events, _ = swipe(3, 0.0, dx=-0.6, steps=12)
        self.assertEqual(self.feed(events), ["swipe_3_left"])

    def test_small_movement_does_not_swipe(self):
        events, _ = swipe(3, 0.0, dx=-0.05)
        self.assertEqual(self.feed(events), [])


class FalsePositiveTest(EngineTest):
    def test_tap_then_drag_is_not_a_tap(self):
        events, end = tap(1, 0.0)
        drag = [
            ev(DOWN, 0, 0.3, 0.5, end + 0.3),
            ev(MOVE, 0, 0.7, 0.5, end + 0.9),
            ev(UP, 0, 0.7, 0.5, end + 0.95),
        ]
        second, _ = tap(1, end + 1.2)
        self.assertEqual(self.feed(events + drag + second), [])

    def test_drag_never_emits_a_gesture(self):
        events = [
            ev(DOWN, 0, 0.2, 0.2, 0.0),
            ev(MOVE, 0, 0.5, 0.4, 0.05),
            ev(MOVE, 0, 0.8, 0.7, 0.10),
            ev(UP, 0, 0.8, 0.7, 0.15),
        ]
        self.assertEqual(self.feed(events), [])

    def test_pointer_jitter_within_tolerance_still_taps(self):
        events, end = tap(1, 0.0)
        jitter = [
            ev(DOWN, 0, 0.50, 0.50, end + 0.2),
            ev(MOVE, 0, 0.505, 0.502, end + 0.24),
            ev(UP, 0, 0.505, 0.502, end + 0.27),
        ]
        self.assertEqual(self.feed(events + jitter), ["double_tap_1"])

    def test_vertical_and_horizontal_combined_is_not_a_swipe(self):
        events = [
            ev(DOWN, 0, 0.5, 0.5, 0.0),
            ev(DOWN, 1, 0.5, 0.5, 0.005),
            ev(DOWN, 2, 0.5, 0.5, 0.010),
            ev(MOVE, 0, 0.6, 0.55, 0.05),
            ev(MOVE, 1, 0.6, 0.55, 0.05),
            ev(MOVE, 2, 0.6, 0.55, 0.05),
            ev(UP, 0, 0.6, 0.55, 0.08),
            ev(UP, 1, 0.6, 0.55, 0.08),
            ev(UP, 2, 0.6, 0.55, 0.08),
        ]
        self.assertEqual(self.feed(events), [])


if __name__ == "__main__":
    unittest.main()
