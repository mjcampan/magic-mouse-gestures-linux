"""Reader tests: the idle tick that lets a deferred double tap fire (S5, S9)."""

import itertools
import os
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


def report_events(fingers, timestamp, down):
    """One kernel report touching `fingers` slots at `timestamp`."""
    codes = evdev.ecodes
    events = []
    for slot in range(fingers):
        events.append(FakeEvent(codes.EV_ABS, codes.ABS_MT_SLOT, slot, timestamp))
        if down:
            events.append(FakeEvent(codes.EV_ABS, codes.ABS_MT_TRACKING_ID,
                                    7 + slot, timestamp))
            events.append(FakeEvent(codes.EV_ABS, codes.ABS_MT_POSITION_X, 500,
                                    timestamp))
            events.append(FakeEvent(codes.EV_ABS, codes.ABS_MT_POSITION_Y, 500,
                                    timestamp))
        else:
            events.append(FakeEvent(codes.EV_ABS, codes.ABS_MT_TRACKING_ID, -1,
                                    timestamp))
    events.append(FakeEvent(codes.EV_SYN, codes.SYN_REPORT, 0, timestamp))
    return events


def multi_tap(fingers, t0, hold=0.08):
    """Events of a `fingers`-finger tap starting at kernel clock `t0`."""
    events = (report_events(fingers, t0, True)
              + report_events(fingers, t0 + hold, False))
    return events, t0 + hold


class ScriptedDevice(FakeDevice):
    """Fake device backed by a real pipe fd, replaying one event per read()."""

    def __init__(self, events, failure):
        super().__init__()
        self._read_fd, self._write_fd = os.pipe()
        self.fd = self._read_fd
        self._events = list(events)
        self._failure = failure
        # One readiness byte per scripted event, so select() wakes up for each.
        for _ in self._events:
            os.write(self._write_fd, b"x")

    def read(self):
        # python-evdev's InputDevice.read() is a generator function: it yields
        # every pending InputEvent and raises when iterated with no events left.
        os.read(self._read_fd, 1)
        if self._events:
            yield self._events.pop(0)
            return
        raise self._failure

    def trigger(self):
        """Make the pipe readable so the next read() hits the failure."""
        os.write(self._write_fd, b"x")

    def close(self):
        os.close(self._read_fd)
        os.close(self._write_fd)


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


class ReaderRunTest(unittest.TestCase):
    """S9: run() dispatches handle() and idle-tick gestures and raises OSError."""

    def test_run_dispatches_handle_and_tick_gestures_then_raises_oserror(self):
        events = []
        first_two, end = multi_tap(2, 1000.00)
        second_two, end = multi_tap(2, end + 0.25)
        events += first_two + second_two  # double_tap_2 fired by handle()
        first_one, end = multi_tap(1, end + 0.25)
        second_one, end = multi_tap(1, end + 0.25)
        events += first_one + second_one  # double_tap_1 deferred to the tick
        device = ScriptedDevice(events, failure=OSError("device gone"))
        self.addCleanup(device.close)
        engine = GestureEngine(Tuning(), triple_taps={1})
        # The monotonic clock advances 1 s per call, so the first idle tick lands
        # well past the double tap gap window.
        reader = TouchReader(
            device, engine, monotonic=itertools.count(0.0, 1.0).__next__
        )
        seen = []

        def on_gesture(gesture):
            seen.append(gesture.kind)
            if gesture.kind == "double_tap_1":
                device.trigger()

        with self.assertRaises(OSError):
            reader.run(on_gesture)
        self.assertEqual(seen, ["double_tap_2", "double_tap_1"])


if __name__ == "__main__":
    unittest.main()
