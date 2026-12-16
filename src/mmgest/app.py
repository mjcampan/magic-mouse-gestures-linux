"""GTK4/libadwaita configurator for the Magic Mouse gesture daemon.

The window has four pages: the gesture bindings, the sensitivity thresholds, a
live calibration view that reads the mouse read-only, and a status page with the
service state. All values are validated by `mmgest.settings` before anything is
written, and nothing here duplicates that logic.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import service  # noqa: E402
from .config import Config, bound_triple_taps  # noqa: E402
from .gestures import DOWN, MOVE, UP, GestureEngine, Tuning  # noqa: E402
from .i18n import T, language_name, tf  # noqa: E402
from .reader import DeviceNotFound, TouchReader, find_device  # noqa: E402
from .settings import (  # noqa: E402
    DIRECTIONS,
    KINDS,
    KEY_CODES,
    KNOBS,
    MODIFIER_ORDER,
    Settings,
    defaults,
    describe,
    find_conflicts,
    gesture_hint,
    gesture_name,
    gesture_names,
    gesture_title,
    list_backups,
    pretty,
    load_or_defaults,
    load_settings,
    restore,
    save,
    to_key_spec,
)

APP_ID = "org.mmgest.MmgestConfig"

# Names GDK reports that the input-event table spells differently.
KEYSYM_ALIASES = {
    "page_up": "pageup",
    "page_down": "pagedown",
    "prior": "pageup",
    "next": "pagedown",
    "return": "enter",
    "kp_enter": "enter",
    "back_space": "backspace",
    "escape": "escape",
    "print": "print",
    "menu": "menu",
    "left": "left",
    "right": "right",
    "up": "up",
    "down": "down",
}
MODIFIER_KEYSYMS = {
    "control_l", "control_r", "shift_l", "shift_r", "alt_l", "alt_r",
    "super_l", "super_r", "meta_l", "meta_r", "caps_lock", "num_lock",
}


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "magic-mouse-gestures" / "config.toml"


def keysym_to_name(keyval: int) -> str | None:
    from gi.repository import Gdk

    raw = Gdk.keyval_name(keyval)
    if not raw:
        return None
    name = raw.lower()
    if name in KEYSYM_ALIASES:
        return KEYSYM_ALIASES[name]
    if len(name) == 1:
        return name
    if name.startswith("f") and name[1:].isdigit():
        return name
    return name if name.isalpha() else None


def modifiers_from_state(state) -> list[str]:
    from gi.repository import Gdk

    found = []
    if state & Gdk.ModifierType.CONTROL_MASK:
        found.append("ctrl")
    if state & Gdk.ModifierType.SHIFT_MASK:
        found.append("shift")
    if state & Gdk.ModifierType.ALT_MASK:
        found.append("alt")
    if state & Gdk.ModifierType.SUPER_MASK:
        found.append("super")
    return found


class KeyCaptureDialog(Adw.Window):
    """Modal window that turns a key press into a ydotool key specification."""

    def __init__(self, parent, title: str, on_captured):
        super().__init__(transient_for=parent, modal=True, title=title)
        self._on_captured = on_captured
        self._modifiers: list[str] = []

        self.set_default_size(440, 340)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(24)
        box.set_margin_bottom(24)
        box.set_margin_start(24)
        box.set_margin_end(24)
        self._label = Gtk.Label(label=T("Press the key combination now"))
        self._label.add_css_class("title-2")
        self._hint = Gtk.Label(
            label=T("Modifiers are captured as you hold them. Esc cancels.")
        )
        self._hint.add_css_class("dim-label")
        box.append(self._label)
        box.append(self._hint)
        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        # The compositor swallows its own shortcuts (Super+A opens the app grid),
        # so those combinations never reach this window: offer a picker instead.
        picker_hint = Gtk.Label(
            label=T(
                "GNOME grabs Super combinations such as Super+A before the window "
                "sees them, so choose those here."
            )
        )
        picker_hint.set_wrap(True)
        picker_hint.add_css_class("dim-label")
        box.append(picker_hint)
        modifier_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        modifier_row.set_halign(Gtk.Align.CENTER)
        self._modifier_buttons: dict[str, Gtk.ToggleButton] = {}
        for name in MODIFIER_ORDER:
            button = Gtk.ToggleButton(label=pretty(name))
            modifier_row.append(button)
            self._modifier_buttons[name] = button
        box.append(modifier_row)
        choice_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._key_names = sorted(KEY_CODES, key=lambda name: pretty(name).lower())
        self._key_choice = Gtk.DropDown.new_from_strings(
            [T("modifiers only"), *[pretty(name) for name in self._key_names]]
        )
        self._key_choice.set_hexpand(True)
        use_button = Gtk.Button(label=T("Use this combination"))
        use_button.add_css_class("suggested-action")
        use_button.connect("clicked", self._on_use_choice)
        choice_row.append(self._key_choice)
        choice_row.append(use_button)
        box.append(choice_row)
        self.set_content(box)

        controller = Gtk.EventControllerKey()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.connect("key-pressed", self._on_key)
        self.add_controller(controller)

    def _on_key(self, _controller, keyval, _keycode, state):
        from gi.repository import Gdk

        name = Gdk.keyval_name(keyval)
        if name is None:
            return True
        lowered = name.lower()
        if lowered == "escape" and not (state & Gdk.ModifierType.CONTROL_MASK):
            self.close()
            return True
        if lowered in MODIFIER_KEYSYMS:
            self._modifiers = modifiers_from_state(state)
            shown = "+".join(m.capitalize() for m in self._modifiers)
            self._label.set_label(
                f"{shown}+…" if shown else T("Press the key combination now…")
            )
            return True
        key = keysym_to_name(keyval)
        if key is None:
            self._hint.set_label(tf("{name} has no input-event code yet", name=name))
            return True
        try:
            spec = to_key_spec(modifiers_from_state(state), key)
        except ValueError as error:
            self._hint.set_label(str(error))
            return True
        self._on_captured(spec)
        self.close()
        return True

    def _on_use_choice(self, *_args) -> None:
        """Build the combination from the picker, for keys GNOME intercepts."""
        modifiers = [
            name for name, button in self._modifier_buttons.items()
            if button.get_active()
        ]
        selected = self._key_choice.get_selected()
        key = None if selected == 0 else self._key_names[selected - 1]
        try:
            spec = to_key_spec(modifiers, key)
        except ValueError as error:
            self._hint.set_label(str(error))
            return
        self._on_captured(spec)
        self.close()


class ConfiguratorWindow(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Magic Mouse")
        self.set_default_size(820, 720)
        self.path = config_path()
        self.settings, self._load_error = load_or_defaults(
            self.path if self.path.exists() else None
        )
        self._dirty = False
        self._calibration_thread: threading.Thread | None = None
        self._calibration_stop = threading.Event()

        self.toasts = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.apply_button = Gtk.Button(label=T("Apply"))
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", self._on_apply)
        header.pack_end(self.apply_button)

        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu = Gtk.Popover()
        menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        menu_box.set_margin_top(6)
        menu_box.set_margin_bottom(6)
        for label, handler in (
            (T("Reset to defaults"), self._on_reset),
            (T("Restore last backup"), self._on_restore),
            (T("Edit file manually"), self._on_open_folder),
        ):
            item = Gtk.Button(label=label)
            item.add_css_class("flat")
            item.connect("clicked", handler)
            menu_box.append(item)
        menu.set_child(menu_box)
        menu_button.set_popover(menu)
        header.pack_end(menu_button)

        stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher()
        switcher.set_stack(stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        self.gestures_page, self.gestures_group = self._build_gestures_page()
        self.tuning_page, self.tuning_box = self._build_tuning_page()
        self.calibrate_page, self.calibration_rows = self._build_calibrate_page()
        self.status_page, self.status_box = self._build_status_page()

        stack.add_titled(self.gestures_page, "gestures", T("Gestures"))
        stack.add_titled(self.tuning_page, "tuning", T("Sensitivity"))
        stack.add_titled(self.calibrate_page, "calibrate", T("Calibrate"))
        stack.add_titled(self.status_page, "status", T("Status"))
        stack.connect("notify::visible-child-name", self._on_page_changed)

        toolbar.add_top_bar(header)
        toolbar.set_content(stack)
        self.toasts.set_child(toolbar)
        self.set_content(self.toasts)

        self.refresh_gestures()
        self.refresh_tuning()
        self.refresh_status()
        if self._load_error:
            # Tell the user why their bindings look like defaults before they touch
            # anything, instead of failing while the window is being built.
            GLib.idle_add(self._report_load_error)

    def _report_load_error(self) -> bool:
        self._ask(T("Invalid configuration"), self._load_error or "", lambda: None)
        return False

    # -- helper widgets ---------------------------------------------------

    def _toast(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=message, timeout=4))

    def _mark_dirty(self) -> None:
        if not self._dirty:
            self._dirty = True
            self.apply_button.add_css_class("suggested-action")

    def _ask(self, heading: str, body: str, on_accept) -> None:
        dialog = Adw.MessageDialog(transient_for=self, heading=heading, body=body)
        dialog.add_response("cancel", T("Cancel"))
        dialog.add_response("accept", T("Continue"))
        dialog.set_response_appearance("accept", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", lambda _d, response: on_accept() if response == "accept" else None)
        dialog.present()

    # -- gestures page ----------------------------------------------------

    def _build_gestures_page(self):
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title=T("Gestures"),
            description=T(
                "Capture a key combination instead of typing codes. Two gestures "
                "must not press the same combination."
            ),
        )
        page.add(group)
        self.conflicts_row = Adw.ActionRow(title=T("Conflicts"), subtitle=T("none"))
        self.conflicts_row.set_visible(False)
        group.add(self.conflicts_row)
        return page, group

    def refresh_gestures(self) -> None:
        for row in getattr(self, "_gesture_rows", []):
            self.gestures_group.remove(row)
        self.gestures_group.remove(self.conflicts_row)
        self._gesture_rows = []
        for name in gesture_names(self.settings.actions):
            row = Adw.ActionRow(
                title=gesture_title(name),
                subtitle=describe(self.settings.actions[name]) or T("not bound"),
            )
            change = Gtk.Button(
                label=T("Capture") if not self.settings.actions[name] else T("Change")
            )
            change.add_css_class("flat")
            change.connect("clicked", lambda _b, n=name: self._capture(n))
            test = Gtk.Button(label=T("Test"))
            test.add_css_class("flat")
            test.set_sensitive(bool(self.settings.actions[name]))
            test.connect("clicked", lambda _b, n=name: self._test(n))
            disable = Gtk.Button(icon_name="edit-clear-symbolic")
            disable.add_css_class("flat")
            disable.set_tooltip_text(T("Unbind this gesture"))
            disable.connect("clicked", lambda _b, n=name: self._unbind(n))
            row.add_suffix(change)
            row.add_suffix(test)
            row.add_suffix(disable)
            self.gestures_group.add(row)
            self._gesture_rows.append(row)

        add_row = Adw.ActionRow(
            title=T("Add a gesture"),
            subtitle=T("Bind another finger count or direction"),
        )
        add_button = Gtk.Button(label=T("Add"))
        add_button.add_css_class("flat")
        add_button.connect("clicked", self._add_gesture)
        add_row.add_suffix(add_button)
        self.gestures_group.add(add_row)
        self._gesture_rows.append(add_row)
        self.gestures_group.add(self.conflicts_row)
        self._refresh_conflicts()

    def _refresh_conflicts(self) -> None:
        problems = find_conflicts(self.settings.actions)
        if problems:
            self.conflicts_row.set_visible(True)
            self.conflicts_row.set_subtitle("\n".join(problems))
        else:
            self.conflicts_row.set_visible(False)

    def _capture(self, name: str) -> None:
        def captured(spec: str) -> None:
            self.settings.actions[name] = spec
            self._mark_dirty()
            self.refresh_gestures()
            self._toast(tf("{title} now presses {keys}", title=gesture_title(name), keys=describe(spec)))

        KeyCaptureDialog(self, tf("Capture for {title}", title=gesture_title(name)), captured).present()

    def _unbind(self, name: str) -> None:
        self.settings.actions[name] = ""
        self._mark_dirty()
        self.refresh_gestures()

    def _test(self, name: str) -> None:
        spec = self.settings.actions[name]
        ok, detail = service.press(spec, self.settings.key_delay_ms)
        self._toast(
            tf("Pressed {keys}", keys=describe(spec)) if ok else tf("Failed: {detail}", detail=detail)
        )

    def _add_gesture(self, *_args) -> None:
        # Connected to a GtkButton `clicked` signal, which passes the button.
        dialog = Adw.MessageDialog(transient_for=self, heading=T("Add a gesture"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        # The labels are translated; the action name is built from the internal
        # identifiers so a Spanish UI still writes swipe_3_left. The kind is a
        # linked row of toggle buttons, not a dropdown: a collapsed dropdown hid
        # "Triple tap" and defaulted to an already-bound double tap.
        kind_choices = [T("Double tap"), T("Triple tap"), T("Swipe")]
        kind_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        kind_box.add_css_class("linked")
        kind_buttons: list[Gtk.ToggleButton] = []
        for index, label in enumerate(kind_choices):
            button = Gtk.ToggleButton(label=label)
            button.set_hexpand(True)
            if index > 0:
                button.set_group(kind_buttons[0])
            kind_buttons.append(button)
            kind_box.append(button)
        kind_buttons[0].set_active(True)
        fingers = Gtk.SpinButton.new_with_range(1, 6, 1)
        fingers.set_value(2)
        directions = Gtk.DropDown.new_from_strings([T(name) for name in DIRECTIONS])
        direction_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        direction_row.append(Gtk.Label(label=T("Direction"), xalign=0))
        directions.set_hexpand(True)
        direction_row.append(directions)
        kind_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        kind_row.append(Gtk.Label(label=T("Kind"), xalign=0))
        kind_row.append(kind_box)
        box.append(kind_row)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.append(Gtk.Label(label=T("Fingers"), xalign=0))
        fingers.set_hexpand(True)
        row.append(fingers)
        box.append(row)
        box.append(direction_row)

        def selected_kind() -> str:
            for index, button in enumerate(kind_buttons):
                if button.get_active():
                    return KINDS[index]
            return KINDS[0]

        def sync_direction_row(*_args):
            direction_row.set_visible(selected_kind() == "swipe")

        for button in kind_buttons:
            button.connect("toggled", sync_direction_row)
        sync_direction_row()
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", T("Cancel"))
        dialog.add_response("accept", T("Add"))
        dialog.set_response_appearance("accept", Adw.ResponseAppearance.SUGGESTED)

        def on_response(_dialog, response):
            if response != "accept":
                return
            count = int(fingers.get_value())
            chosen = selected_kind()
            direction = DIRECTIONS[directions.get_selected()] if chosen == "swipe" else None
            name = gesture_name(chosen, count, direction)
            existing = self.settings.actions.get(name)
            if existing:
                self._toast(tf("{title} already exists", title=gesture_title(name)))
                return
            self.settings.actions[name] = ""
            self._mark_dirty()
            self.refresh_gestures()
            self._capture(name)

        dialog.connect("response", on_response)
        dialog.present()

    # -- sensitivity page -------------------------------------------------

    def _build_tuning_page(self):
        page = Adw.PreferencesPage()
        box = Adw.PreferencesGroup(
            title=T("Sensitivity"),
            description=T(
                "Ranges, defaults and hints come from the daemon's own limits. "
                "Use Calibrate to see the effect on your hardware."
            ),
        )
        page.add(box)
        return page, box

    def refresh_tuning(self) -> None:
        for row in getattr(self, "_tuning_rows", []):
            self.tuning_box.remove(row)
        self._tuning_rows = []
        for knob in KNOBS:
            value = self.settings.tuning.get(knob.name, knob.default)
            if knob.integer:
                row = Adw.SpinRow.new_with_range(knob.minimum, knob.maximum, knob.step)
                row.set_value(int(round(value)))
                row.connect("notify::value", lambda r, k=knob: self._set_tuning(k, r.get_value()))
            else:
                row = Adw.ActionRow(title=T(knob.title))
                scale = Gtk.Scale.new_with_range(
                    Gtk.Orientation.HORIZONTAL, knob.minimum, knob.maximum, knob.step
                )
                scale.set_value(value)
                scale.set_size_request(260, -1)
                scale.set_draw_value(True)
                scale.set_digits(3 if knob.maximum < 1 else 0)
                scale.connect("value-changed", lambda s, k=knob: self._set_tuning(k, s.get_value()))
                row.add_suffix(scale)
                row.set_activatable_widget(scale)
            row.set_title(T(knob.title))
            row.set_subtitle(
                tf(
                    "{range} {unit} · default {default} · raise when {raise_when}; "
                    "lower when {lower_when}",
                    range=f"{knob.minimum:g}..{knob.maximum:g}",
                    unit=T(knob.unit),
                    default=f"{knob.default:g}",
                    raise_when=T(knob.raise_hint),
                    lower_when=T(knob.lower_hint),
                )
            )
            self.tuning_box.add(row)
            self._tuning_rows.append(row)

    def _set_tuning(self, knob, value: float) -> None:
        self.settings.tuning[knob.name] = round(float(value), 4)
        self._mark_dirty()

    # -- calibrate page ---------------------------------------------------

    def _build_calibrate_page(self):
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title=T("Calibrate"),
            description=T(
                "Reads the mouse read-only while the daemon keeps working. Perform a "
                "gesture and watch the numbers against the current thresholds."
            ),
        )
        self.calibration_switch = Adw.SwitchRow(
            title=T("Live reading"), subtitle=T("Nothing is pressed while calibrating")
        )
        self.calibration_switch.connect("notify::active", self._toggle_calibration)
        group.add(self.calibration_switch)

        rows = {}
        for key, title in (
            ("fingers", "Fingers on the surface"),
            ("travel", "Travel (fraction of the surface)"),
            ("duration", "Contact duration"),
            ("gesture", "Would be recognised as"),
        ):
            row = Adw.ActionRow(title=T(title), subtitle="—")
            group.add(row)
            rows[key] = row
        self.calibration_bar = Gtk.LevelBar()
        self.calibration_bar.set_min_value(0.0)
        self.calibration_bar.set_max_value(1.0)
        self.calibration_bar.set_value(0.0)
        group.add(self.calibration_bar)
        page.add(group)
        return page, rows

    def _toggle_calibration(self, row, _param) -> None:
        if row.get_active():
            self._start_calibration()
        else:
            self._stop_calibration()

    def _start_calibration(self) -> None:
        if self._calibration_thread is not None:
            return
        self._calibration_stop.clear()
        self._calibration_thread = threading.Thread(target=self._calibration_loop, daemon=True)
        self._calibration_thread.start()

    def _stop_calibration(self) -> None:
        self._calibration_stop.set()

    def _calibration_loop(self) -> None:
        engine = GestureEngine(
            Tuning(**self.settings.tuning),
            triple_taps=bound_triple_taps(self.settings.actions),
        )
        threshold = float(self.settings.tuning.get("swipe_threshold", 0.15))
        try:
            config = Config.load(self.path if self.path.exists() else None)
            device = find_device(config)
        except (DeviceNotFound, ValueError) as error:
            GLib.idle_add(self._calibration_message, str(error))
            return
        reader = TouchReader(device, engine)
        pressed: dict[int, tuple[float, float, float]] = {}

        def report(event) -> None:
            if event.kind == DOWN:
                pressed[event.slot] = (event.x, event.y, event.t)
            elif event.kind == UP:
                pressed.pop(event.slot, None)
            if event.kind not in (DOWN, MOVE):
                return
            travel = 0.0
            duration = 0.0
            for x0, y0, t0 in pressed.values():
                travel = max(travel, ((event.x - x0) ** 2 + (event.y - y0) ** 2) ** 0.5)
                duration = max(duration, (event.t - t0) * 1000.0)
            GLib.idle_add(
                self._calibration_update, len(pressed), travel, duration, threshold, None
            )

        original_feed = engine.feed

        def feed(event):
            gestures = original_feed(event)
            for gesture in gestures:
                GLib.idle_add(self._calibration_gesture, gesture.kind)
            report(event)
            return gestures

        engine.feed = feed  # type: ignore[assignment]
        try:
            for event in device.read_loop():
                if self._calibration_stop.is_set():
                    break
                reader.handle(event)
        except OSError:
            GLib.idle_add(
                self._calibration_message, T("The mouse went away; stop and retry.")
            )
        finally:
            device.close()
            GLib.idle_add(self._calibration_finished)

    def _calibration_message(self, message: str) -> bool:
        self.calibration_rows["fingers"].set_subtitle(message)
        self.calibration_switch.set_active(False)
        self._calibration_thread = None
        return False

    def _calibration_finished(self) -> bool:
        self._calibration_thread = None
        self.calibration_switch.set_active(False)
        return False

    def _calibration_update(self, fingers, travel, duration, threshold, _unused) -> bool:
        self.calibration_rows["fingers"].set_subtitle(f"{fingers}")
        if travel >= threshold:
            self.calibration_rows["travel"].set_subtitle(
                tf(
                    "{travel} of {threshold} needed — over the threshold",
                    travel=f"{travel:.3f}",
                    threshold=f"{threshold:.3f}",
                )
            )
        else:
            self.calibration_rows["travel"].set_subtitle(
                tf(
                    "{travel} of {threshold} needed",
                    travel=f"{travel:.3f}",
                    threshold=f"{threshold:.3f}",
                )
            )
        self.calibration_rows["duration"].set_subtitle(
            tf("{ms} ms", ms=f"{duration:.0f}")
        )
        self.calibration_bar.set_value(min(1.0, travel / threshold if threshold else 0.0))
        return False

    def _calibration_gesture(self, kind: str) -> bool:
        self.calibration_rows["gesture"].set_subtitle(
            f"{gesture_title(kind)} "
            f"({describe(self.settings.actions.get(kind, '')) or T('unbound')})"
        )
        return False

    # -- status page ------------------------------------------------------

    def _build_status_page(self):
        page = Adw.PreferencesPage()
        box = Adw.PreferencesGroup(title=T("Status"))
        page.add(box)
        log_group = Adw.PreferencesGroup(title=T("Recent log"))
        self.log_row = Adw.ActionRow(title=T("Last lines"))
        self.log_row.set_subtitle_selectable(True)
        self.log_row.set_subtitle_lines(18)
        log_group.add(self.log_row)
        page.add(log_group)
        return page, box

    def refresh_status(self) -> None:
        for row in getattr(self, "_status_rows", []):
            self.status_box.remove(row)
        self._status_rows = []
        enabled = T("enabled") if service.is_enabled() else T("disabled")
        entries = [
            ("Daemon", f"{service.service_state()} ({enabled})"),
            ("Key dispatcher", service.service_state(service.YDOTOOL_UNIT)),
            ("Configuration", str(self.path)),
            ("Language", language_name()),
            (
                "Backups",
                ", ".join(p.name.split(".bak-")[-1] for p in list_backups(self.path)[:3])
                or T("none"),
            ),
        ]
        try:
            config = Config.load(self.path if self.path.exists() else None)
            if config.explicit_device:
                vendor = f"{config.vendor:04x}" if config.vendor is not None else "*"
                product = f"{config.product:04x}" if config.product is not None else "*"
                model = f"{vendor}:{product}"
            else:
                model = T("any Apple Magic Mouse")
            entries.append(("Mouse", model))
        except ValueError as error:
            entries.append(("Mouse", tf("invalid configuration: {error}", error=error)))
        for title, subtitle in entries:
            row = Adw.ActionRow(title=T(title), subtitle=subtitle)
            if title == "Daemon":
                # The daemon is a user service: a config edit or an update only
                # takes effect after a restart, so give it its own button.
                restart = Gtk.Button(label=T("Restart"))
                restart.add_css_class("flat")
                restart.set_tooltip_text(T("Restart mmgest.service"))
                restart.connect("clicked", self._restart_daemon)
                row.add_suffix(restart)
            self.status_box.add(row)
            self._status_rows.append(row)
        self.log_row.set_subtitle(service.journal_tail(service.UNIT, 15) or T("no log lines"))

    # -- actions ----------------------------------------------------------

    def _on_page_changed(self, stack, _param) -> None:
        if stack.get_visible_child_name() == "status":
            self.refresh_status()

    def _restart_daemon(self, *_args) -> None:
        ok, detail = service.restart()
        self.refresh_status()
        if ok:
            self._toast(T("Daemon restarted"))
        else:
            self._ask(T("The daemon did not restart"), detail, lambda: None)

    def _on_apply(self, _button) -> None:
        try:
            backup = save(self.path, self.settings)
        except ValueError as error:
            self._ask(T("Invalid configuration"), str(error), lambda: None)
            return
        except OSError as error:
            self._ask(T("Could not write the file"), str(error), lambda: None)
            return
        ok, detail = service.restart()
        self._dirty = False
        self.apply_button.remove_css_class("suggested-action")
        if ok:
            self.settings = load_settings(self.path)
            self.refresh_gestures()
            self.refresh_tuning()
            self.refresh_status()
            self._toast(
                tf("Saved and the daemon restarted (backup: {name})", name=backup.name)
                if backup
                else T("Saved and the daemon restarted")
            )
        else:
            self._ask(T("Saved, but the daemon did not restart"), detail, lambda: None)

    def _on_reset(self, _button) -> None:
        def accept() -> None:
            self.settings = defaults()
            self._mark_dirty()
            self.refresh_gestures()
            self.refresh_tuning()
            self._toast(T("Defaults restored — press Apply to write them"))

        self._ask(
            T("Reset every value?"),
            T("Thresholds and bindings return to their defaults."),
            accept,
        )

    def _on_restore(self, _button) -> None:
        backups = list_backups(self.path)
        if not backups:
            self._toast(T("There are no backups yet"))
            return

        def accept() -> None:
            try:
                restore(self.path, backups[0])
            except (OSError, ValueError) as error:
                self._ask(T("Could not restore"), str(error), lambda: None)
                return
            self.settings = load_settings(self.path)
            self.refresh_gestures()
            self.refresh_tuning()
            self._toast(tf("Restored {name}", name=backups[0].name))

        self._ask(
            T("Restore the last backup?"),
            tf(
                "{name} will replace the current configuration and the daemon will restart.",
                name=backups[0].name,
            ),
            lambda: (accept(), service.restart()),
        )

    def _on_open_folder(self, _button) -> None:
        service.run(["xdg-open", str(self.path.parent)])


class ConfiguratorApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=0)

    def do_activate(self):
        window = self.props.active_window or ConfiguratorWindow(self)
        window.present()


def build_window(application) -> ConfiguratorWindow:
    """Build the window without running a main loop (used by the smoke test)."""
    return ConfiguratorWindow(application)


def main(argv: list[str] | None = None) -> int:
    return ConfiguratorApp().run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
