"""Tests for configuration loading (spec S6, plus validation of action names)."""

import sys
import tempfile
import re
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest.config import DEFAULT_ACTIONS, Config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


class ConfigTest(unittest.TestCase):
    def write(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return Path(handle.name)

    def test_missing_file_uses_defaults(self):
        config = Config.load(Path("/nonexistent/config.toml"))
        self.assertIsNone(config.vendor)
        self.assertIsNone(config.product)
        self.assertEqual(config.actions, DEFAULT_ACTIONS)

    def test_default_config_accepts_any_apple_magic_mouse(self):
        config = Config.load(Path("/nonexistent/config.toml"))
        # Magic Mouse 1st gen (USB/BT) and Magic Mouse 2 (Bluetooth vendor id).
        self.assertTrue(config.matches_device(0x05AC, 0x030D, True, True))
        self.assertTrue(config.matches_device(0x004C, 0x0269, True, True))

    def test_default_config_rejects_other_mice(self):
        config = Config.load(Path("/nonexistent/config.toml"))
        self.assertFalse(config.matches_device(0x046D, 0xC52B, True, True))
        self.assertFalse(config.matches_device(0x004C, 0x0269, False, True))
        self.assertFalse(config.matches_device(0x004C, 0x0269, True, False))

    def test_explicit_device_still_selects_one_model(self):
        path = self.write("[device]\nvendor = 0x05ac\nproduct = 0x030d\n")
        config = Config.load(path)
        self.assertEqual(config.vendor, 0x05AC)
        self.assertEqual(config.product, 0x030D)
        self.assertTrue(config.matches_device(0x05AC, 0x030D, True, True))
        self.assertFalse(config.matches_device(0x004C, 0x0269, True, True))

    def test_default_actions_cover_every_documented_gesture(self):
        for gesture in (
            "double_tap_1",
            "double_tap_2",
            "swipe_3_left",
            "swipe_3_right",
            "swipe_3_up",
            "swipe_3_down",
        ):
            self.assertIn(gesture, DEFAULT_ACTIONS)

    def test_bound_gestures_use_ydotool_key_syntax(self):
        for gesture in (
            "double_tap_1",
            "double_tap_2",
            "swipe_3_left",
            "swipe_3_right",
        ):
            self.assertRegex(DEFAULT_ACTIONS[gesture], r"^\d+:[01]( \d+:[01])*$")

    def test_vertical_swipes_are_unbound_by_default(self):
        # A stray third contact during a two-finger scroll must never show the desktop.
        self.assertEqual(DEFAULT_ACTIONS["swipe_3_up"], "")
        self.assertEqual(DEFAULT_ACTIONS["swipe_3_down"], "")

    def test_tuning_overrides_are_applied(self):
        path = self.write("[tuning]\nswipe_threshold = 0.3\ntap_max_ms = 150\n")
        config = Config.load(path)
        self.assertAlmostEqual(config.tuning.swipe_threshold, 0.3)
        self.assertAlmostEqual(config.tuning.tap_max_ms, 150)
        self.assertAlmostEqual(config.tuning.tap_max_travel, 0.035)

    def test_actions_can_be_overridden(self):
        path = self.write('[actions]\nswipe_3_left = "106:1 106:0"\n')
        config = Config.load(path)
        self.assertEqual(config.actions["swipe_3_left"], "106:1 106:0")
        self.assertEqual(config.actions["double_tap_1"], DEFAULT_ACTIONS["double_tap_1"])

    def test_unknown_action_is_rejected(self):
        path = self.write('[actions]\nnope = "125:1 125:0"\n')
        with self.assertRaises(ValueError) as caught:
            Config.load(path)
        self.assertIn("nope", str(caught.exception))

    def test_finger_counts_are_rebindable(self):
        path = self.write(
            "[tuning]\nswipe_min_fingers = 4\n"
            '[actions]\nswipe_4_left = "106:1 106:0"\ndouble_tap_3 = "125:1 32:1 32:0 125:0"\n'
        )
        config = Config.load(path)
        self.assertEqual(config.tuning.swipe_min_fingers, 4)
        self.assertEqual(config.actions["swipe_4_left"], "106:1 106:0")
        self.assertEqual(config.actions["double_tap_3"], "125:1 32:1 32:0 125:0")
        self.assertEqual(config.actions["double_tap_1"], DEFAULT_ACTIONS["double_tap_1"])

    def test_a_gesture_can_be_unbound_with_an_empty_string(self):
        config = Config.load(self.write('[actions]\ndouble_tap_2 = ""\n'))
        self.assertEqual(config.actions["double_tap_2"], "")

    def test_triple_tap_names_are_accepted(self):
        path = self.write('[actions]\ntriple_tap_1 = "125:1 32:1 32:0 125:0"\n')
        config = Config.load(path)
        self.assertEqual(config.actions["triple_tap_1"], "125:1 32:1 32:0 125:0")
        self.assertEqual(config.actions["double_tap_1"], DEFAULT_ACTIONS["double_tap_1"])

    def test_triple_tap_with_more_than_ten_fingers_is_rejected(self):
        path = self.write('[actions]\ntriple_tap_11 = "125:1 125:0"\n')
        with self.assertRaises(ValueError) as caught:
            Config.load(path)
        self.assertIn("triple_tap_11", str(caught.exception))

    def test_triple_tap_counts_lists_only_bound_triple_taps(self):
        path = self.write(
            '[actions]\ntriple_tap_2 = "125:1 125:0"\ntriple_tap_3 = ""\n'
        )
        config = Config.load(path)
        self.assertEqual(config.triple_tap_counts, frozenset({2}))
        self.assertEqual(
            Config.load(Path("/nonexistent.toml")).triple_tap_counts, frozenset()
        )

    def test_malformed_direction_is_rejected(self):
        path = self.write('[actions]\nswipe_3_diagonal = "125:1 125:0"\n')
        with self.assertRaises(ValueError):
            Config.load(path)

    def test_malformed_keys_are_rejected(self):
        path = self.write('[actions]\ndouble_tap_1 = "Super"\n')
        with self.assertRaises(ValueError) as caught:
            Config.load(path)
        self.assertIn("keycode", str(caught.exception))


class DeviceRuleTest(unittest.TestCase):
    def test_udev_rule_scopes_uaccess_to_magic_mouse_product_ids(self):
        text = (REPO / "config" / "60-magic-mouse-gestures.rules").read_text()
        rules = [ln for ln in text.splitlines() if 'SUBSYSTEM=="input"' in ln]
        self.assertTrue(rules)
        pairs = set()
        for ln in rules:
            self.assertIn("ID_INPUT_MOUSE", ln)
            self.assertIn('TAG+="uaccess"', ln)
            vendor = re.search(r'id/vendor\}=="([0-9a-f]+)"', ln).group(1)
            product = re.search(r'id/product\}=="([0-9a-f]+)"', ln).group(1)
            self.assertIn(product, ("030d", "0269", "0323"))
            pairs.add((vendor, product))
        self.assertIn(("05ac", "030d"), pairs)
        self.assertIn(("004c", "0269"), pairs)
        self.assertNotIn(("05ac", "030e"), pairs)
        self.assertNotIn(("05ac", "0324"), pairs)


if __name__ == "__main__":
    unittest.main()
