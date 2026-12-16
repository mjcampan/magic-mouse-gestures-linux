"""Tests for gesture dispatch: unbound gestures must stay silent (spec S5)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest.config import DEFAULT_ACTIONS  # noqa: E402
from mmgest.dispatch import Dispatcher  # noqa: E402


class DispatcherTest(unittest.TestCase):
    def setUp(self):
        self.lines = []

    def log(self, message):
        self.lines.append(message)

    def dispatcher(self, actions, dry_run=True):
        return Dispatcher(actions, key_delay_ms=12, dry_run=dry_run, log=self.log)

    def test_bound_gesture_runs_the_configured_keys(self):
        dispatcher = self.dispatcher(DEFAULT_ACTIONS)
        self.assertTrue(dispatcher.fire("double_tap_1"))
        self.assertEqual(self.lines, ["[dry-run] ydotool key -d 12 125:1 125:0"])

    def test_vertical_swipes_are_unbound_by_default_and_silent(self):
        for kind in ("swipe_3_up", "swipe_3_down"):
            self.assertEqual(DEFAULT_ACTIONS[kind], "")
            self.assertFalse(self.dispatcher(DEFAULT_ACTIONS).fire(kind))
        self.assertEqual(self.lines, [])

    def test_unknown_gesture_is_reported(self):
        self.assertFalse(self.dispatcher(DEFAULT_ACTIONS).fire("double_tap_7"))
        self.assertEqual(self.lines, ["no action configured for double_tap_7"])

    def test_missing_ydotool_is_reported_once(self):
        dispatcher = self.dispatcher({"double_tap_1": "125:1 125:0"}, dry_run=False)
        original = sys.modules.get("shutil")
        try:
            import mmgest.dispatch as module

            monkey = type(sys)("shutil")
            monkey.which = lambda _name: None
            sys.modules["shutil"] = monkey
            module.shutil = monkey
            self.assertFalse(dispatcher.fire("double_tap_1"))
            self.assertFalse(dispatcher.fire("double_tap_1"))
        finally:
            sys.modules["shutil"] = original
            import shutil as real

            import mmgest.dispatch as module

            module.shutil = real
        self.assertEqual(
            self.lines, ["ydotool is not installed; run ./install.sh"]
        )


if __name__ == "__main__":
    unittest.main()
