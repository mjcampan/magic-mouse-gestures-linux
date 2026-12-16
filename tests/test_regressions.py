"""Regression tests for false positives found by independent verification.

Each case reproduces a concrete event sequence that used to produce a wrong
gesture (or no gesture at all) and pins the corrected behaviour.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest.gestures import DOWN, MOVE, UP, GestureEngine, TouchEvent, Tuning  # noqa: E402


def ev(kind, slot, x, y, t):
    return TouchEvent(kind, slot, x, y, t)


def three_land(t0=0.0):
    return [ev(DOWN, 0, 0.5, 0.5, t0), ev(DOWN, 1, 0.5, 0.5, t0 + 0.005),
            ev(DOWN, 2, 0.5, 0.5, t0 + 0.010)]


class RegressionTest(unittest.TestCase):
    def setUp(self):
        self.engine = GestureEngine(Tuning())
        self.kinds = []

    def feed(self, events):
        for event in events:
            self.kinds.extend(g.kind for g in self.engine.feed(event))
        return self.kinds


class SwipeFalsePositiveTest(RegressionTest):
    def test_pointer_drag_after_lifting_two_of_three_fingers_is_not_a_swipe(self):
        events = three_land()
        events += [ev(MOVE, slot, 0.55, 0.5, 0.20) for slot in range(3)]
        events += [ev(UP, 0, 0.55, 0.5, 0.25), ev(UP, 1, 0.55, 0.5, 0.25)]
        for step, x in enumerate((0.60, 0.70, 0.85), start=1):
            events.append(ev(MOVE, 2, x, 0.5, 0.25 + step * 0.05))
        events.append(ev(UP, 2, 0.85, 0.5, 0.45))
        self.assertEqual(self.feed(events), [])

    def test_three_finger_swipe_that_loses_a_finger_never_misnames_itself(self):
        events = three_land()
        events += [ev(MOVE, slot, 0.58, 0.5, 0.12) for slot in range(3)]
        events.append(ev(UP, 2, 0.58, 0.5, 0.15))
        for step in range(1, 7):
            x = 0.58 + 0.32 * step / 6
            events.append(ev(MOVE, 0, x, 0.5, 0.15 + step * 0.02))
            events.append(ev(MOVE, 1, x, 0.5, 0.15 + step * 0.02))
        events += [ev(UP, 0, 0.90, 0.5, 0.32), ev(UP, 1, 0.90, 0.5, 0.32)]
        self.assertEqual(self.feed(events), [])

    def test_two_finger_scroll_with_stray_third_contact_is_not_a_swipe(self):
        events = [
            ev(DOWN, 0, 0.5, 0.5, 0.00),
            ev(DOWN, 1, 0.5, 0.5, 0.005),
        ]
        for step in range(1, 5):
            y = 0.5 + 0.05 * step / 4
            events.append(ev(MOVE, 0, 0.5, y, step * 0.05))
            events.append(ev(MOVE, 1, 0.5, y, step * 0.05))
        events.append(ev(DOWN, 2, 0.5, 0.5, 0.21))
        for step in range(1, 6):
            y = 0.55 + 0.20 * step / 5
            for slot in range(3):
                events.append(ev(MOVE, slot, 0.5, y, 0.21 + step * 0.02))
        events += [ev(UP, slot, 0.5, 0.75, 0.35) for slot in range(3)]
        self.assertEqual(self.feed(events), [])

    def test_two_finger_vertical_scroll_is_not_a_swipe(self):
        events = [ev(DOWN, 0, 0.5, 0.5, 0.0), ev(DOWN, 1, 0.5, 0.5, 0.005)]
        for step in range(1, 11):
            y = 0.5 + 0.02 * step
            events.append(ev(MOVE, 0, 0.5, y, step * 0.01))
            events.append(ev(MOVE, 1, 0.5, y, step * 0.01))
        events += [ev(UP, 0, 0.5, 0.7, 0.12), ev(UP, 1, 0.5, 0.7, 0.12)]
        self.assertEqual(self.feed(events), [])


class TapFalseNegativeTest(RegressionTest):
    def test_taps_on_different_slots_still_double_tap(self):
        events = [
            ev(DOWN, 0, 0.5, 0.5, 0.00), ev(UP, 0, 0.5, 0.5, 0.08),
            ev(DOWN, 1, 0.5, 0.5, 0.20), ev(UP, 1, 0.5, 0.5, 0.28),
        ]
        self.assertEqual(self.feed(events), ["double_tap_1"])

    def test_resting_finger_does_not_block_a_double_tap(self):
        events = [
            ev(DOWN, 0, 0.2, 0.2, 0.00),
            ev(DOWN, 1, 0.5, 0.5, 0.20), ev(UP, 1, 0.5, 0.5, 0.28),
            ev(DOWN, 1, 0.5, 0.5, 0.50), ev(UP, 1, 0.5, 0.5, 0.58),
            ev(UP, 0, 0.2, 0.2, 1.00),
        ]
        self.assertEqual(self.feed(events), ["double_tap_1"])

    def test_tap_after_a_resting_finger_lifts_still_double_taps(self):
        events = [
            ev(DOWN, 0, 0.2, 0.2, 0.00),
            ev(DOWN, 1, 0.5, 0.5, 0.20), ev(UP, 1, 0.5, 0.5, 0.28),
            ev(UP, 0, 0.2, 0.2, 0.30),
            ev(DOWN, 1, 0.5, 0.5, 0.35), ev(UP, 1, 0.5, 0.5, 0.43),
        ]
        self.assertEqual(self.feed(events), ["double_tap_1"])

    def test_single_taps_after_a_two_finger_tap_do_not_reuse_its_count(self):
        events = [
            ev(DOWN, 0, 0.5, 0.5, 0.00), ev(DOWN, 1, 0.5, 0.5, 0.01),
            ev(UP, 0, 0.5, 0.5, 0.10), ev(UP, 1, 0.5, 0.5, 0.12),
            ev(DOWN, 0, 0.5, 0.5, 0.15), ev(UP, 0, 0.5, 0.5, 0.23),
            ev(DOWN, 0, 0.5, 0.5, 0.25), ev(UP, 0, 0.5, 0.5, 0.33),
        ]
        self.assertEqual(self.feed(events), ["double_tap_1"])


class StrayEventTest(RegressionTest):
    def test_up_for_an_unknown_slot_does_not_reemit_a_gesture(self):
        events = [
            ev(DOWN, 0, 0.5, 0.5, 0.00), ev(UP, 0, 0.5, 0.5, 0.08),
            ev(UP, 9, 0.5, 0.5, 0.09),
            ev(DOWN, 0, 0.5, 0.5, 0.20), ev(UP, 0, 0.5, 0.5, 0.28),
        ]
        self.assertEqual(self.feed(events), ["double_tap_1"])

    def test_two_fingers_that_lift_apart_are_one_touch_not_two_taps(self):
        # Real capture: two fingers landed 0.4 apart and lifted 120 ms apart, which
        # used to chain into double_tap_1 (overview) instead of one 2-finger touch.
        events = [
            ev(DOWN, 2, 0.249, 0.161, 0.00),
            ev(DOWN, 3, 0.626, 0.100, 0.01),
            ev(UP, 2, 0.249, 0.161, 0.08),
            ev(UP, 3, 0.595, 0.120, 0.20),
        ]
        self.assertEqual(self.feed(events), [])

    def test_a_short_contact_that_travelled_kills_the_tap(self):
        # Real capture: one finger stayed put while the other travelled 3.7% of the
        # surface in under 200 ms. That is a movement, not a tap, and it used to
        # chain with the still finger into double_tap_1 (overview).
        events = [
            ev(DOWN, 2, 0.249, 0.161, 0.00),
            ev(DOWN, 3, 0.626, 0.100, 0.01),
            ev(UP, 2, 0.249, 0.161, 0.08),
            ev(UP, 3, 0.595, 0.120, 0.20),
            ev(DOWN, 2, 0.249, 0.161, 0.30),
            ev(DOWN, 3, 0.626, 0.100, 0.31),
            ev(UP, 2, 0.249, 0.161, 0.38),
            ev(UP, 3, 0.595, 0.120, 0.50),
        ]
        self.assertEqual(self.feed(events), [])

    def test_two_still_fingers_lifting_apart_are_one_two_finger_touch(self):
        events = [
            ev(DOWN, 2, 0.249, 0.161, 0.00),
            ev(DOWN, 3, 0.626, 0.100, 0.01),
            ev(UP, 2, 0.249, 0.161, 0.08),
            ev(UP, 3, 0.626, 0.100, 0.20),
            ev(DOWN, 2, 0.249, 0.161, 0.30),
            ev(DOWN, 3, 0.626, 0.100, 0.31),
            ev(UP, 2, 0.249, 0.161, 0.38),
            ev(UP, 3, 0.626, 0.100, 0.50),
        ]
        self.assertEqual(self.feed(events), ["double_tap_2"])

    def test_a_lost_finger_up_does_not_brick_the_engine_forever(self):
        # A sleeping Bluetooth mouse can swallow the UP of a contact. Without a
        # watchdog that phantom finger keeps _fingers non-empty, so no tap ever
        # closes and no swipe ever re-arms again.
        # The phantom must sit on a slot that is never reused: a later DOWN on the
        # same slot would silently overwrite it and hide the defect.
        self.feed([ev(DOWN, 3, 0.5, 0.5, 0.00)])
        self.assertEqual(self.engine.stale_resets, 0)
        after = [
            ev(DOWN, 0, 0.5, 0.5, 10.00), ev(UP, 0, 0.5, 0.5, 10.08),
            ev(DOWN, 0, 0.5, 0.5, 10.20), ev(UP, 0, 0.5, 0.5, 10.28),
        ]
        self.assertEqual(self.feed(after), ["double_tap_1"])
        self.assertEqual(self.engine.stale_resets, 1)

    def test_swipes_keep_working_after_a_stale_reset(self):
        self.feed([ev(DOWN, 7, 0.5, 0.5, 0.00)])
        swipe = [
            ev(DOWN, 0, 0.5, 0.5, 10.00), ev(DOWN, 1, 0.5, 0.5, 10.005),
            ev(DOWN, 2, 0.5, 0.5, 10.010),
        ]
        for step in range(1, 7):
            for slot in range(3):
                swipe.append(ev(MOVE, slot, 0.5 - 0.35 * step / 6, 0.5, 10.02 + step * 0.012))
        swipe += [ev(UP, slot, 0.15, 0.5, 10.20) for slot in range(3)]
        self.assertEqual(self.feed(swipe), ["swipe_3_left"])

    def test_reset_forgets_a_pending_tap_across_a_reconnect(self):
        events = [ev(DOWN, 0, 0.5, 0.5, 0.00), ev(UP, 0, 0.5, 0.5, 0.08)]
        self.feed(events)
        self.engine.reset()
        after = [ev(DOWN, 0, 0.5, 0.5, 0.20), ev(UP, 0, 0.5, 0.5, 0.28)]
        self.assertEqual(self.feed(after), [])

    def test_move_for_an_unknown_slot_is_ignored(self):
        events = [ev(MOVE, 7, 0.9, 0.9, 0.0)]
        self.assertEqual(self.feed(events), [])


if __name__ == "__main__":
    unittest.main()
