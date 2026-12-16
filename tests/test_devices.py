"""Tests for Magic Mouse detection: model matching, device pick and call sites."""

import ast
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import evdev  # noqa: E402

from mmgest import reader  # noqa: E402
from mmgest.config import Config  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def load_text(text):
    handle = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False)
    handle.write(text)
    handle.close()
    return Path(handle.name)


def fake_device(path, vendor, product, multitouch, pointer):
    device = mock.Mock()
    device.path = path
    device.name = f"dev-{vendor:04x}:{product:04x}"
    device.phys = "x"
    device.uniq = ""
    device.info.vendor = vendor
    device.info.product = product
    device.close = lambda: None
    caps = {}
    if multitouch:
        caps[evdev.ecodes.EV_ABS] = [
            evdev.ecodes.ABS_MT_POSITION_X, evdev.ecodes.ABS_MT_POSITION_Y
        ]
    if pointer:
        caps[evdev.ecodes.EV_REL] = [evdev.ecodes.REL_X, evdev.ecodes.REL_Y]
    device.capabilities.return_value = caps
    return device


class ConfigMatchTest(unittest.TestCase):
    def test_default_template_is_unpinned_and_accepts_both_apple_vendors(self):
        config = Config.load(REPO / "config" / "config.toml")
        self.assertIsNone(config.vendor)
        self.assertIsNone(config.product)
        self.assertFalse(config.explicit_device)
        self.assertTrue(config.matches_device(0x05AC, 0x030D, True, True))
        self.assertTrue(config.matches_device(0x004C, 0x0269, True, True))

    def test_rejects_apple_keyboard_or_trackpad_and_other_vendors(self):
        config = Config.load(Path("/nonexistent/config.toml"))
        self.assertFalse(config.matches_device(0x05AC, 0x0250, False, False))
        self.assertFalse(config.matches_device(0x05AC, 0x030E, True, False))
        self.assertFalse(config.matches_device(0x004C, 0x0269, True, False))
        self.assertFalse(config.matches_device(0x046D, 0xC52B, True, True))

    def test_explicit_override_pins_a_model(self):
        both = Config.load(load_text("[device]\nvendor = 0x05ac\nproduct = 0x030d\n"))
        self.assertTrue(both.matches_device(0x05AC, 0x030D, True, True))
        self.assertFalse(both.matches_device(0x004C, 0x0269, True, True))


class FindDeviceTest(unittest.TestCase):
    def find(self, config, devices):
        by_path = {d.path: d for d in devices}
        with mock.patch.object(evdev, "list_devices", return_value=list(by_path)), \
             mock.patch.object(evdev, "InputDevice", side_effect=lambda p: by_path[p]):
            return reader.find_device(config)

    def test_default_accepts_both_models_and_skips_keyboard_and_trackpad(self):
        config = Config.load(Path("/nonexistent/config.toml"))
        mm1 = fake_device("/dev/input/event1", 0x05AC, 0x030D, True, True)
        mm2 = fake_device("/dev/input/event2", 0x004C, 0x0269, True, True)
        kb = fake_device("/dev/input/event3", 0x05AC, 0x0250, False, False)
        pad = fake_device("/dev/input/event4", 0x05AC, 0x030E, True, False)
        self.assertIs(self.find(config, [mm1]), mm1)
        self.assertIs(self.find(config, [mm2]), mm2)
        self.assertIs(self.find(config, [kb, pad, mm2]), mm2)
        with self.assertRaises(reader.DeviceNotFound):
            self.find(config, [kb, pad])

    def test_pinned_config_selects_only_that_model(self):
        pinned = Config(vendor=0x05AC, product=0x030D)
        mm1 = fake_device("/dev/input/event1", 0x05AC, 0x030D, True, True)
        mm2 = fake_device("/dev/input/event2", 0x004C, 0x0269, True, True)
        self.assertIs(self.find(pinned, [mm2, mm1]), mm1)
        with self.assertRaises(reader.DeviceNotFound):
            self.find(pinned, [mm2])


class CallSiteTest(unittest.TestCase):
    def test_every_find_device_call_passes_one_config(self):
        for name in ("app.py", "cli.py"):
            tree = ast.parse((REPO / "src" / "mmgest" / name).read_text())
            calls = [
                node for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "find_device"
            ]
            self.assertTrue(calls, name)
            for call in calls:
                self.assertEqual(
                    len(call.args), 1,
                    f"{name}:{call.lineno} find_device takes one Config argument",
                )
                self.assertFalse(call.keywords, f"{name}:{call.lineno}")


if __name__ == "__main__":
    unittest.main()
