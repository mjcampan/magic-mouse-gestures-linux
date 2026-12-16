"""Tests for the translation layer (Spanish UI requested by the user)."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mmgest import i18n  # noqa: E402
from mmgest.i18n import CATALOG_ES, T, set_language, tf  # noqa: E402
from mmgest.settings import (  # noqa: E402
    KNOBS,
    defaults,
    gesture_hint,
    gesture_title,
    render,
    to_key_spec,
)


class DetectionTest(unittest.TestCase):
    def tearDown(self):
        set_language(i18n.LANGUAGE)

    def test_explicit_variable_wins(self):
        with mock.patch.dict("os.environ", {"MMGEST_LANG": "es_ES.UTF-8"}, clear=True):
            self.assertEqual(i18n._detect_language(), "es")
        with mock.patch.dict("os.environ", {"MMGEST_LANG": "en"}, clear=True):
            self.assertEqual(i18n._detect_language(), "en")

    def test_session_locale_is_used_when_not_forced(self):
        with mock.patch.dict("os.environ", {"LANG": "es_ES.UTF-8"}, clear=True):
            self.assertEqual(i18n._detect_language(), "es")
        with mock.patch.dict("os.environ", {"LANG": "en_US.UTF-8"}, clear=True):
            self.assertEqual(i18n._detect_language(), "en")

    def test_unknown_locale_falls_back_to_english(self):
        with mock.patch.dict("os.environ", {"LANG": "de_DE.UTF-8"}, clear=True):
            self.assertEqual(i18n._detect_language(), "en")

    def test_unsupported_language_is_refused(self):
        with self.assertRaises(ValueError):
            set_language("fr")


class TranslationTest(unittest.TestCase):
    def tearDown(self):
        set_language(i18n.LANGUAGE)

    def test_english_is_identity(self):
        set_language("en")
        self.assertEqual(T("Apply"), "Apply")
        self.assertEqual(tf("Saved and the daemon restarted (backup: {name})", name="x"),
                         "Saved and the daemon restarted (backup: x)")

    def test_spanish_translates_and_formats(self):
        set_language("es")
        self.assertEqual(T("Apply"), "Aplicar")
        self.assertEqual(tf("Restored {name}", name="copia.toml"), "Restaurado copia.toml")

    def test_unknown_string_is_left_alone(self):
        set_language("es")
        self.assertEqual(T("something nobody translated"), "something nobody translated")

    def test_every_knob_metadata_is_translated(self):
        set_language("en")
        english = {
            knob.name: (knob.title, knob.unit, knob.raise_hint, knob.lower_hint)
            for knob in KNOBS
        }
        set_language("es")
        for knob in KNOBS:
            title, unit, raise_hint, lower_hint = english[knob.name]
            for text in (title, unit, raise_hint, lower_hint):
                self.assertIn(text, CATALOG_ES, f"missing translation for {text!r}")
                # "ms" is the same word in both languages; everything else must change
                if text != "ms":
                    self.assertNotEqual(T(text), text, f"untranslated knob text {text!r}")

    def test_gesture_titles_and_hints_are_translated(self):
        names = ["double_tap_1", "double_tap_2", "triple_tap_1", "triple_tap_3",
                 "swipe_3_left", "swipe_3_right", "swipe_4_up", "swipe_2_down"]
        set_language("en")
        english = {n: (gesture_title(n), gesture_hint(n)) for n in names}
        set_language("es")
        for name in names:
            title, hint = gesture_title(name), gesture_hint(name)
            self.assertNotEqual(title, english[name][0], f"title not translated: {name}")
            self.assertNotEqual(hint, english[name][1], f"hint not translated: {name}")
            if name.startswith("swipe_"):
                self.assertIn("hacia", title)

    def test_spanish_direction_words(self):
        set_language("es")
        self.assertEqual(gesture_title("swipe_3_left"), "Swipe de 3 dedos hacia izquierda")

    def test_conflict_message_is_translated(self):
        set_language("es")
        from mmgest.settings import find_conflicts

        problems = find_conflicts({"double_tap_1": to_key_spec([], "a"),
                                   "swipe_2_left": to_key_spec([], "a")})
        self.assertEqual(len(problems), 1)
        self.assertIn("misma combinación", problems[0])


class GeneratedFileStabilityTest(unittest.TestCase):
    def tearDown(self):
        set_language(i18n.LANGUAGE)

    def test_the_config_file_is_not_rewritten_in_another_language(self):
        settings = defaults()
        set_language("en")
        english = render(settings)
        set_language("es")
        spanish = render(settings)
        self.assertEqual(english, spanish)
        self.assertIn("raise when", english)
        self.assertNotIn("subilo cuando", english)


if __name__ == "__main__":
    unittest.main()
