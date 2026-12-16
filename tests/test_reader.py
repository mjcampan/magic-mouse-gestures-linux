"""Reader tests: the idle tick that lets a deferred double tap fire."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import evdev  # noqa: E402

from mmgest.gestures import GestureEngine, Tuning  # noqa: E402
from mmgest.reader import TouchReader  # noqa: E402


class FakeEvent:
    def __init__(self, kind, code, value, timestamp):
        self.type = kind
        self.code = code
        self.value = value
        self._timestamp = timestamp

    def timestamp(self):
        return self._timestamp


class FakeDevice:
    def __init__(self):
        self.path = "/dev/input/event9"
        self.name = "fake magic mouse"
        self.phys = "x"
        self.uniq = ""
        self.info = mock.Mock(vendor=0x004C, product=0x0269)
        self.fd = -1

    def capabilities(self, absinfo=False):
        return {
            evdev.ecodes.EV_ABS: [
                evdev.ecodes.ABS_MT_POSITION_X,
                evdev.ecodes.ABS_MT_POSITION_Y,
            ]
        }

    def absinfo(self, code):
        return None


def touch_events(t0, down=True):
    """A kernel report with a one-finger tap at kernel clock `t0`."""
    codes = evdev.ecodes
    reports = []
    if down:
        reports.append([(codes.ABS_MT_SLOT, 0), (codes.ABS_MT_TRACKING_ID, 7),
                        (codes.ABS_MT_POSITION_X, 500), (codes.ABS_MT_POSITION_Y, 500)])
    else:
        reports.append([(codes.ABS_MT_SLOT, 0), (codes.ABS_MT_TRACKING_ID, -1)])
    events = []
    for index, report in enumerate(reports):
        timestamp = t0 + index * 0.001
        for code, value in report:
            events.append(FakeEvent(codes.EV_ABS, code, value, timestamp))
        events.append(FakeEvent(codes.EV_SYN, codes.SYN_REPORT, 0, timestamp))
    return events


class ReaderTickTest(unittest.TestCase):
    """S5: a bound triple tap defers the double tap until the window expires."""

    def setUp(self):
        self.clock = [0.0]
        self.engine = GestureEngine(Tuning(), triple_taps={1})
        self.reader = TouchReader(
            FakeDevice(), self.engine, monotonic=lambda: self.clock[0]
        )

    def play(self, events):
        found = []
        for event in events:
            found.extend(g.kind for g in self.reader.handle(event))
        return found

    def two_taps(self):
        # Kernel clock lives far from our monotonic clock on purpose.
        first = touch_events(1000.00) + touch_events(1000.08, down=False)
        second = touch_events(1000.33) + touch_events(1000.41, down=False)
        return first + second

    def test_tick_fires_the_deferred_double_tap_after_the_window(self):
        self.assertEqual(self.play(self.two_taps()), [])
        self.clock[0] = 0.20
        self.assertEqual([g.kind for g in self.reader._tick()], [])
        self.clock[0] = 0.90
        self.assertEqual([g.kind for g in self.reader._tick()], ["double_tap_1"])
        self.assertEqual([g.kind for g in self.reader._tick()], [])

    def test_tick_before_any_event_does_nothing(self):
        self.assertEqual([g.kind for g in self.reader._tick()], [])


if __name__ == "__main__":
    unittest.main()
