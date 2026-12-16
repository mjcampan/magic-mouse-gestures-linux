"""Tests for the pure configuration layer (specs S2, S3, S4, S5, S6)."""

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest.config import TUNING_RANGES, Config  # noqa: E402
from mmgest.settings import (  # noqa: E402
    KNOBS,
    Settings,
    combination,
    defaults,
    describe,
    find_conflicts,
    gesture_names,
    gesture_title,
    list_backups,
    load_settings,
    render,
    restore,
    save,
    to_key_spec,
)


class KeySpecTest(unittest.TestCase):
    def test_single_modifier_and_key(self):
        self.assertEqual(to_key_spec(["ctrl"], "h"), "29:1 35:1 35:0 29:0")

    def test_modifier_order_is_canonical(self):
        self.assertEqual(
            to_key_spec(["super", "ctrl"], "a"), to_key_spec(["ctrl", "super"], "a")
        )
        self.assertTrue(to_key_spec(["super", "ctrl"], "a").startswith("29:1 125:1"))

    def test_two_modifiers_release_in_reverse(self):
        self.assertEqual(
            to_key_spec(["ctrl", "alt"], "h"), "29:1 56:1 35:1 35:0 56:0 29:0"
        )

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(ValueError):
            to_key_spec([], "nonsense")
        with self.assertRaises(ValueError):
            to_key_spec(["hyper"], "a")

    def test_describe_round_trip(self):
        self.assertEqual(describe(to_key_spec(["ctrl", "alt"], "h")), "Ctrl+Alt+H")
        self.assertEqual(describe("125:1 109:1 109:0 125:0"), "Super+PageDown")
        self.assertEqual(describe(""), "")

    def test_combination_ignores_order(self):
        first = combination("29:1 56:1 35:1 35:0 56:0 29:0")
        second = combination("56:1 29:1 35:1 35:0 56:0 29:0")
        self.assertEqual(first, second)

    def test_unreadable_spec_has_no_combination(self):
        self.assertIsNone(combination("Super"))
        self.assertIsNone(combination("125:2 125:0"))


class ConflictTest(unittest.TestCase):
    def test_same_combination_in_any_order_conflicts(self):
        problems = find_conflicts(
            {"double_tap_1": "125:1 125:0", "swipe_3_up": "125:1 125:0"}
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("Super", problems[0])

    def test_different_combinations_do_not_conflict(self):
        self.assertEqual(find_conflicts(dict(defaults().actions)), [])

    def test_the_same_action_on_two_and_three_fingers_is_not_a_conflict(self):
        problems = find_conflicts(
            {
                "swipe_2_left": "125:1 109:1 109:0 125:0",
                "swipe_3_left": "125:1 109:1 109:0 125:0",
            }
        )
        self.assertEqual(problems, [])

    def test_different_gestures_with_the_same_keys_still_conflict(self):
        problems = find_conflicts(
            {
                "swipe_2_left": "125:1 109:1 109:0 125:0",
                "swipe_2_right": "125:1 109:1 109:0 125:0",
            }
        )
        self.assertEqual(len(problems), 1)

    def test_unbound_gestures_never_conflict(self):
        problems = find_conflicts({"double_tap_1": "", "double_tap_2": ""})
        self.assertEqual(problems, [])

    def test_unreadable_combination_is_reported(self):
        problems = find_conflicts({"double_tap_1": "Super"})
        self.assertEqual(len(problems), 1)


class RenderTest(unittest.TestCase):
    def test_render_does_not_pin_a_single_model(self):
        text = render(defaults())
        self.assertNotRegex(text, r"(?m)^product = ")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(text)
            config = Config.load(path)
        self.assertIsNone(config.product)
        self.assertTrue(config.matches_device(0x004C, 0x0269, True, True))

    def test_render_keeps_an_explicit_device_override(self):
        settings = replace(defaults(), vendor=0x05AC, product=0x030D)
        text = render(settings)
        self.assertRegex(text, r"(?m)^vendor = 0x05ac$")
        self.assertRegex(text, r"(?m)^product = 0x030d$")

    def test_render_documents_every_knob_and_reloads_cleanly(self):
        text = render(defaults())
        for knob in KNOBS:
            self.assertIn(f"{knob.name} = ", text)
            self.assertIn(knob.raise_hint, text)
        self.assertIn("double_tap_1 = \"125:1 125:0\"", text)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(text)
            config = Config.load(path)
        self.assertEqual(config.actions["double_tap_1"], "125:1 125:0")
        self.assertEqual(config.key_delay_ms, 12)

    def test_rendered_values_are_the_settings_values(self):
        settings = defaults()
        settings.tuning["swipe_threshold"] = 0.25
        settings.actions["swipe_2_left"] = "105:1 105:0"
        text = render(settings)
        self.assertIn("swipe_threshold = 0.25", text)
        self.assertIn('swipe_2_left = "105:1 105:0"', text)

    def test_gesture_titles(self):
        from mmgest.i18n import set_language

        set_language("en")  # the label depends on the session language
        self.addCleanup(set_language, "es")
        self.assertEqual(gesture_title("double_tap_1"), "Double tap, 1 finger")
        self.assertEqual(gesture_title("double_tap_3"), "Double tap, 3 fingers")
        self.assertEqual(gesture_title("swipe_3_left"), "Swipe 3 fingers left")

    def test_display_order_groups_double_taps_then_swipes(self):
        names = gesture_names(defaults().actions)
        self.assertEqual(names[0], "double_tap_1")
        self.assertLess(names.index("double_tap_2"), names.index("swipe_3_left"))


class SaveTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "config.toml"

    def test_first_save_creates_no_backup(self):
        self.assertIsNone(save(self.path, defaults()))
        self.assertTrue(self.path.exists())

    def test_second_save_keeps_a_backup_with_the_old_content(self):
        save(self.path, defaults())
        old = self.path.read_text()
        changed = defaults()
        changed.tuning["swipe_threshold"] = 0.3
        backup = save(self.path, changed)
        self.assertIsNotNone(backup)
        self.assertEqual(Path(backup).read_text(), old)
        self.assertIn("swipe_threshold = 0.3", self.path.read_text())
        self.assertEqual(len(list_backups(self.path)), 1)

    def test_out_of_range_value_is_refused_and_leaves_the_file_untouched(self):
        save(self.path, defaults())
        before = self.path.read_text()
        broken = defaults()
        broken.tuning["swipe_min_fingers"] = 0
        with self.assertRaises(ValueError) as caught:
            save(self.path, broken)
        self.assertIn("swipe_min_fingers", str(caught.exception))
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual(list_backups(self.path), [])

    def test_invalid_action_is_refused(self):
        broken = defaults()
        broken.actions["swipe_9_diagonal"] = "125:1 125:0"
        with self.assertRaises(ValueError):
            save(self.path, broken)

    def test_restore_returns_to_the_backup_and_keeps_the_replaced_file(self):
        save(self.path, defaults())
        original = self.path.read_text()
        changed = defaults()
        changed.tuning["tap_max_ms"] = 300
        backup = save(self.path, changed)
        replaced = restore(self.path, backup)
        self.assertEqual(self.path.read_text(), original)
        self.assertIsNotNone(replaced)
        self.assertEqual(Path(replaced).read_text(), self.path.read_text().replace(
            "tap_max_ms = 220", "tap_max_ms = 300"
        ))

    def test_restore_removes_nothing_when_the_target_is_absent(self):
        save(self.path, defaults())
        backup = save(self.path, defaults())
        self.path.unlink()
        self.assertIsNone(restore(self.path, backup))
        self.assertTrue(self.path.exists())

    def test_load_settings_returns_effective_values(self):
        path = Path(self.folder.name) / "absent.toml"
        settings = load_settings(path)
        self.assertEqual(settings.actions["double_tap_1"], "125:1 125:0")
        self.assertEqual(settings.tuning["swipe_min_fingers"], 3.0)


class MetadataTest(unittest.TestCase):
    def test_every_range_has_a_knob_and_vice_versa(self):
        names = {knob.name for knob in KNOBS}
        self.assertEqual(names, set(TUNING_RANGES))

    def test_knob_bounds_and_defaults_come_from_the_single_source(self):
        for knob in KNOBS:
            low, high = TUNING_RANGES[knob.name]
            self.assertEqual((knob.minimum, knob.maximum), (low, high))
            self.assertGreaterEqual(knob.default, knob.minimum)
            self.assertLessEqual(knob.default, knob.maximum)

    def test_rendering_a_partial_settings_object_uses_defaults(self):
        partial = Settings(actions=dict(defaults().actions), tuning={})
        text = render(partial)
        self.assertIn("swipe_threshold = 0.15", text)


if __name__ == "__main__":
    unittest.main()
