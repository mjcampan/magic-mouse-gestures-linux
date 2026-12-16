"""Tests for the pure configuration layer (specs S2, S3, S4, S5, S6)."""

import ast
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest.config import ACTION_NAME, TUNING_RANGES, Config  # noqa: E402
from mmgest.i18n import set_language  # noqa: E402
from mmgest.settings import (  # noqa: E402
    DIRECTIONS,
    KNOBS,
    Settings,
    combination,
    defaults,
    describe,
    find_conflicts,
    gesture_family,
    gesture_hint,
    gesture_name,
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
        """Regression: the default actions keep their order."""
        names = gesture_names(defaults().actions)
        self.assertEqual(names[0], "double_tap_1")
        self.assertLess(names.index("double_tap_2"), names.index("swipe_3_left"))


class GestureNameTest(unittest.TestCase):
    def tearDown(self):
        set_language("en")

    def test_swipe_name_uses_the_internal_direction_in_every_language(self):
        # The dialog used to build the name from the translated dropdown label,
        # which produced swipe_3_izquierda on a Spanish desktop.
        for language in ("en", "es"):
            set_language(language)
            for fingers in range(1, 7):
                for direction in DIRECTIONS:
                    name = gesture_name("swipe", fingers, direction)
                    self.assertEqual(name, f"swipe_{fingers}_{direction}")
                    self.assertRegex(name, ACTION_NAME)

    def test_tap_names_ignore_the_direction(self):
        self.assertEqual(gesture_name("double", 3), "double_tap_3")
        self.assertEqual(gesture_name("triple", 1), "triple_tap_1")
        self.assertEqual(gesture_name("triple", 2, "left"), "triple_tap_2")

    def test_unknown_kind_or_missing_direction_is_refused(self):
        with self.assertRaises(ValueError):
            gesture_name("quadruple", 1)
        with self.assertRaises(ValueError):
            gesture_name("swipe", 3)
        with self.assertRaises(ValueError):
            gesture_name("swipe", 3, "diagonal")
        with self.assertRaises(ValueError):
            gesture_name("triple", 0)

    def test_every_dialog_name_reloads_in_the_daemon_loader(self):
        set_language("es")
        for fingers in range(1, 7):
            for direction in DIRECTIONS:
                name = gesture_name("swipe", fingers, direction)
                self.assertRegex(name, ACTION_NAME)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            settings = defaults()
            for kind, fingers, direction in (
                ("double", 3, None), ("triple", 2, None), ("swipe", 2, "up")
            ):
                settings.actions[gesture_name(kind, fingers, direction)] = "125:1 125:0"
            save(path, settings)
            loaded = Config.load(path)
        self.assertIn("triple_tap_2", loaded.actions)
        self.assertIn("swipe_2_up", loaded.actions)


class ConfiguratorNameSourceTest(unittest.TestCase):
    """S1: the add-gesture dialog never builds a name from a translated label."""

    def test_add_gesture_dialog_builds_names_with_gesture_name(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        tree = ast.parse(source.read_text())
        dialog = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_add_gesture"
        )
        called = [
            node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
            for node in ast.walk(dialog)
            if isinstance(node, ast.Call)
            and isinstance(node.func, (ast.Attribute, ast.Name))
        ]
        self.assertNotIn("get_string", called)
        self.assertIn("gesture_name", called)

    def test_add_gesture_dialog_offers_all_three_kinds_as_visible_buttons(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        tree = ast.parse(source.read_text())
        dialog = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_add_gesture"
        )
        text = ast.unparse(dialog)
        for literal in ("'Double tap'", "'Triple tap'", "'Swipe'"):
            self.assertIn(literal, text)
        self.assertIn("Gtk.ToggleButton", text)


class CaptureFallbackTest(unittest.TestCase):
    """Keys GNOME grabs (Super+A) need a picker, not a live key press."""

    def test_capture_dialog_has_a_manual_combination_picker(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        tree = ast.parse(source.read_text())
        dialog = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef) and node.name == "KeyCaptureDialog"
        )
        text = ast.unparse(dialog)
        self.assertIn("'Use this combination'", text)
        self.assertIn("Gtk.ToggleButton", text)
        self.assertIn("KEY_CODES", text)
        self.assertIn("to_key_spec", text)

    def test_every_listed_key_builds_a_spec_with_super(self):
        from mmgest.settings import KEY_CODES, pretty

        for key in KEY_CODES:
            spec = to_key_spec(["super"], key)
            self.assertEqual(spec, f"125:1 {KEY_CODES[key]}:1 {KEY_CODES[key]}:0 125:0")
            self.assertTrue(pretty(key))
        self.assertTrue(all(pretty(a) for a in ("ctrl", "shift", "alt", "super")))

    def test_a_modifier_alone_is_a_valid_combination(self):
        self.assertEqual(to_key_spec(["super"], None), "125:1 125:0")
        self.assertEqual(to_key_spec(["ctrl", "super"], None), "29:1 125:1 125:0 29:0")
        self.assertEqual(combination("125:1 125:0"), (frozenset(), "super"))
        self.assertTrue(describe("125:1 125:0"))
        with self.assertRaises(ValueError):
            to_key_spec([], None)

    def test_picker_offers_modifiers_only(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        text = ast.unparse(ast.parse(source.read_text()))
        self.assertIn("modifiers only", text)

    def test_super_a_is_the_combination_the_user_asked_for(self):
        self.assertEqual(to_key_spec(["super"], "a"), "125:1 30:1 30:0 125:0")


class SignalHandlerArityTest(unittest.TestCase):
    """GTK passes the emitting widget to a `clicked` handler."""

    def test_every_clicked_handler_accepts_the_emitting_widget(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        tree = ast.parse(source.read_text())
        methods = {
            node.name: node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        checked = 0
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "connect" and len(node.args) >= 2):
                continue
            signal, handler = node.args[0], node.args[1]
            if not (isinstance(signal, ast.Constant) and signal.value == "clicked"):
                continue
            target = handler
            # a lambda ignores or names its own parameters, so only check methods
            if not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                    and target.value.id == "self"):
                continue
            method = methods.get(target.attr)
            self.assertIsNotNone(method, f"unknown handler {target.attr}")
            takes_widget = method.args.vararg is not None or any(
                arg.arg != "self" for arg in method.args.args
            )
            self.assertTrue(takes_widget, f"{target.attr} cannot receive the clicked widget")
            checked += 1
        self.assertGreater(checked, 0)


class ConfiguratorRestartButtonTest(unittest.TestCase):
    """The status page offers a Restart button for the user service."""

    def test_status_page_has_a_restart_button_that_restarts_the_service(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        tree = ast.parse(source.read_text())
        methods = {
            node.name: node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        self.assertIn("_restart_daemon", methods)
        status = methods["refresh_status"]
        self.assertIn("self._restart_daemon", ast.unparse(status))
        handler = ast.unparse(methods["_restart_daemon"])
        self.assertIn("service.restart()", handler)

    def test_restart_strings_are_translated(self):
        from mmgest.i18n import CATALOG_ES, T

        set_language("es")
        self.addCleanup(set_language, "en")
        for text in ("Restart", "Daemon restarted", "The daemon did not restart",
                     "Restart mmgest.service"):
            self.assertIn(text, CATALOG_ES)
            self.assertNotEqual(T(text), text)


class TripleTapMetadataTest(unittest.TestCase):
    def tearDown(self):
        set_language("en")

    def test_title_and_hint(self):
        set_language("en")
        self.assertEqual(gesture_title("triple_tap_1"), "Triple tap, 1 finger")
        self.assertEqual(gesture_title("triple_tap_3"), "Triple tap, 3 fingers")
        self.assertEqual(
            gesture_hint("triple_tap_1"),
            "Tap the surface three times with 1 finger without dragging.",
        )
        self.assertEqual(
            gesture_hint("triple_tap_3"),
            "Tap the surface three times with 3 fingers without dragging.",
        )

    def test_triple_tap_is_its_own_family(self):
        self.assertEqual(gesture_family("triple_tap_2"), "triple_tap")
        self.assertEqual(gesture_family("double_tap_2"), "double_tap")

    def test_display_order_groups_double_tap_triple_tap_then_swipes(self):
        names = gesture_names(
            {"swipe_3_left": "", "triple_tap_1": "", "double_tap_2": ""}
        )
        self.assertEqual(names, ["double_tap_2", "triple_tap_1", "swipe_3_left"])

    def test_render_documents_a_triple_tap_and_reloads(self):
        settings = defaults()
        settings.actions["triple_tap_2"] = "125:1 125:0"
        text = render(settings)
        self.assertIn("Tap the surface three times with 2 fingers", text)
        self.assertIn("triple_tap_2 = ", text)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(text)
            config = Config.load(path)
        self.assertEqual(config.actions["triple_tap_2"], "125:1 125:0")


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


class BrokenConfigTest(unittest.TestCase):
    """The configurator must open even when the file the daemon rejects is there."""

    def test_invalid_config_falls_back_to_defaults_with_the_error(self):
        from mmgest.settings import load_or_defaults

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text('[actions]\ntriple_tap_0 = "125:1 125:0"\n')
            settings, error = load_or_defaults(path)
        self.assertEqual(settings.actions["double_tap_1"], "125:1 125:0")
        self.assertIsNotNone(error)
        self.assertIn("triple_tap_0", error)

    def test_valid_and_missing_configs_report_no_error(self):
        from mmgest.settings import load_or_defaults

        settings, error = load_or_defaults(Path("/nonexistent/config.toml"))
        self.assertIsNone(error)
        self.assertEqual(settings.actions["double_tap_1"], "125:1 125:0")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            save(path, defaults())
            settings, error = load_or_defaults(path)
        self.assertIsNone(error)
        self.assertEqual(settings.actions["double_tap_1"], "125:1 125:0")

    def test_window_uses_the_fallback_and_reports_the_error(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "mmgest" / "app.py")
        tree = ast.parse(source.read_text())
        init = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
            and "self.path = config_path()" in ast.unparse(node)
        )
        text = ast.unparse(init)
        self.assertIn("load_or_defaults", text)
        self.assertIn("_report_load_error", text)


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
