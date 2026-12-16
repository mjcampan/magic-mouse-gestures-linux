# Architecture

`mmgest` turns the multitouch surface of an Apple Magic Mouse into macOS-style
gestures on Linux/Wayland. This document describes the layers, the module map,
the gesture recognizer, the service lifecycle and the security model.

## Why userspace is needed

| Layer | What it exposes |
| --- | --- |
| Hardware | A capacitive multitouch surface (the top of the mouse). |
| Kernel (`hid_magicmouse`) | Protocol-B multitouch (`ABS_MT_SLOT`, `ABS_MT_TRACKING_ID`, `ABS_MT_POSITION_X/Y`) next to `REL_X/Y` and `REL_WHEEL`. It converts one finger into pointer motion and two fingers into a scroll wheel. |
| libinput / Mutter | The device has no `BTN_TOOL_FINGER`/`BTN_TOUCH`, so it is classified as a pointer, not a touchpad. No swipe/pinch events are emitted and no GNOME extension can see them. |
| Userspace (`mmgest`) | Reads the touch surface **without grabbing it**, recognizes the gestures the driver does not produce, and dispatches them as key presses. |

Because the device is never grabbed (`EVIOCGRAB`), pointer motion, clicks and
two-finger scrolling keep working through the kernel driver while the daemon runs.

## Process and data flow

```
                    ┌──────────────────────────────┐
                    │ /dev/input/eventN (uaccess)  │
                    └──────────────┬───────────────┘
                                   │ evdev events (blocking read)
                                   ▼
┌─────────────┐   TouchEvent   ┌───────────┐   Gesture    ┌─────────────┐
│  reader.py  │ ─────────────► │gestures.py│ ───────────► │ dispatch.py │
│ (protocol-B │  down/move/up  │ (pure     │  kind,       │ (ydotool    │
│  → Touch)   │                │  states)  │  fingers     │  subprocess)│
└─────────────┘                └───────────┘              └──────┬──────┘
                                                                │ ydotool key -d N ...
                                                                ▼
                                                        ┌───────────────┐
                                                        │ ydotoold      │
                                                        │ /dev/uinput   │
                                                        │ → compositor  │
                                                        └───────────────┘
```

Two processes exist in a normal installation:

- `mmgest.service` (user unit) — the daemon, `python3 -m mmgest.cli`.
- `ydotool.service` (user unit) — `ydotoold`, which owns the `/dev/uinput`
  access and executes the synthetic key presses.

The configurator (`mmgest-config` → `python3 -m mmgest.app`) is a separate
foreground GTK4/libadwaita process; it reads the same configuration file, writes
it back through the daemon's validation, and restarts `mmgest.service`.

## Module map

| Module | Responsibility | Depends on |
| --- | --- | --- |
| `src/mmgest/gestures.py` | Pure gesture recognizer: `TouchEvent`, `Gesture`, `Tuning`, `GestureEngine`. No I/O, no clock, deterministic. | standard library |
| `src/mmgest/config.py` | Typed configuration (`Config`, `Tuning`, `DEFAULT_ACTIONS`), validation of action names/keys, threshold ranges, device matching (`matches_device`). | `gestures` |
| `src/mmgest/reader.py` | Device discovery (`find_device`), capability checks (`has_multitouch`, `has_pointer`), protocol-B decoding (`TouchReader`). Read-only, never grabs. | `evdev`, `config`, `gestures` |
| `src/mmgest/dispatch.py` | Runs `ydotool key` for a gesture, reports missing binary / dead `ydotoold` once, supports `--dry-run`. | standard library |
| `src/mmgest/cli.py` | Argument parsing, config loading, main loop, reconnect loop, `--list-devices`. | all of the above |
| `src/mmgest/service.py` | System interaction for the GUI: systemd user state, restart with active confirmation, journal tail, test press. | `dispatch` |
| `src/mmgest/settings.py` | Pure configuration layer for frontends: knob metadata, key-code tables, combination parsing, conflict detection, render/save/restore with backup. No GUI import. | `config`, `i18n` |
| `src/mmgest/i18n.py` | English source strings + Spanish catalog; locale detection and `MMGEST_LANG` override. | standard library |
| `src/mmgest/app.py` | GTK4/libadwaita configurator: Gestures, Sensitivity, Calibrate, Status pages. | `gi`, other modules |
| `bin/mmgest`, `bin/mmgest-config` | Launchers that add `src/` to `PYTHONPATH` and run the modules; installed as symlinks in `~/.local/bin`. | bash, python3 |

## Device matching

`find_device(config)` enumerates readable input devices with `evdev.list_devices()`
(that helper only returns nodes the process can open) and returns the first match,
preferring a node with protocol-B multitouch.

- **Automatic mode** (`vendor` and `product` omitted, the default):
  `Config.matches_device(vendor, product, multitouch, pointer)` accepts a node when
  - the vendor is Apple's USB vendor id `0x05ac` or Apple's Bluetooth SIG company id
    `0x004c`, and
  - it reports `ABS_MT_POSITION_X` and `ABS_MT_POSITION_Y` (protocol-B touch
    surface), and
  - it reports `REL_X` and `REL_Y` (pointer axes).
  This accepts Magic Mouse 1st gen (`05ac:030d`), Magic Mouse 2 (`05ac:0269` /
  `004c:0269`) and Magic Mouse 2 USB-C (`05ac:0323` / `004c:0323`), while rejecting
  Apple keyboards (no multitouch) and Magic Trackpads (no relative pointer axes).
- **Pinned mode** (`vendor` and/or `product` set in `[device]`): only the
  configured id(s) match, and a match without multitouch is accepted as a fallback
  so a sibling node (buttons, consumer control) cannot shadow the touch surface.
  This keeps old single-model configurations working unchanged.

Node names are not reliable: a Bluetooth Magic Mouse 2 often reports a generic name
such as "System Administrator's Mouse". Matching uses ids and capabilities only.

## Protocol-B decoding

`TouchReader` follows the kernel multitouch protocol B on the same event node that
carries pointer motion:

- `ABS_MT_SLOT` selects the active slot.
- `ABS_MT_TRACKING_ID` ≥ 0 starts a contact; < 0 ends it.
- `ABS_MT_POSITION_X/Y` update the slot position, normalised to `0..1` over the
  device's reported axis range (`absinfo.min..max`), so thresholds do not depend on
  the hardware's absolute coordinate range. Y grows downwards (evdev convention).
- `SYN_REPORT` flushes one frame: every tracked slot emits `DOWN` (first frame) or
  `MOVE`, and released slots emit `UP` with the timestamp of the frame.
- `SYN_DROPPED` resets every tracked contact (the kernel lost events).
- A slot reused inside one report releases the previous contact first.

The reader never grabs the device, so pointer motion and scrolling are unaffected.

## Gesture recognizer

`GestureEngine.feed(event)` receives one normalized `TouchEvent` and returns zero
or more `Gesture(kind, fingers)` objects. The engine is pure: timestamps come from
the events, which makes every behaviour unit-testable without hardware.

State kept by the engine: per-slot `_Finger` (origin, current position, start time,
maximum travel), the current touch sequence start, swipe arming/firing flags and
origin centroid, a pending tap group, the last finalized tap, and a taint flag.

### Contacts and stale resets

- A `DOWN` while no finger is tracked starts a new touch sequence.
- If a sequence has contacts and the gap between consecutive events exceeds
  `contact_timeout_ms` (default 2000 ms), the engine resets instead of staying
  stuck forever. This recovers from lost `UP` events (a sleeping Bluetooth mouse,
  a dropped report) and increments `stale_resets` so the daemon can log it.

### Taps and double taps

A contact is a **tap** when it lifts with

- duration ≤ `tap_max_ms` (default 220 ms), and
- maximum travel from its origin ≤ `tap_max_travel` (default 0.035 of the surface).

Taps are grouped per touch sequence:

- Contacts that lift within `tap_group_ms` of each other (default 60 ms) form one
  group, so a two-finger tap counts as two fingers, not two separate taps.
- A short contact that travelled too far taints the pending group and drops it, so
  a scroll flick is not promoted to a double tap.
- Groups are finalized when all fingers have lifted. A group of `N` fingers
  becomes `double_tap_N` when a previous finalized group had the same finger count,
  ended before the new group started, and the gap is within `double_tap_gap_ms`
  (default 400 ms). A resting finger or a finger that lands later cannot turn a
  one-finger tap into a two-finger tap: the previous group must be over before the
  next group starts.
- A third group of the same finger count, still inside `double_tap_gap_ms`, turns
  the chain into `triple_tap_N` and no `double_tap_N` fires. The engine only waits
  for that third tap on finger counts with a bound `triple_tap_N`
  (`Config.triple_tap_counts`); for those the `double_tap_N` is emitted by
  `GestureEngine.tick(now)` once the window expires. The reader drives that tick
  from a 50 ms `select` timeout while the device is idle, translating the
  monotonic clock into the kernel event clock with the offset learned from the
  last event.
- Single taps do not emit anything.

### Swipes

A swipe fires at most once per touch sequence and requires:

1. **Arming**: at least `swipe_min_fingers` (default 3) contacts are down within
   `swipe_arm_window_ms` (default 120 ms) of the first contact of the sequence. The
   centroid at arm time is the swipe origin. All fingers must land together, so a
   two-finger scroll that a third finger brushes never arms a swipe.
2. **Threshold**: the centroid must travel at least `swipe_threshold` (default 0.15
   of the surface) from the origin while still having at least `swipe_min_fingers`
   contacts down.
3. **Axis dominance**: `|dx| ≥ |dy| · swipe_axis_ratio` (default 1.4) for a
   horizontal swipe, or the symmetric condition for a vertical swipe. Anything in
   between is ignored (no diagonal gestures).
4. **Direction**: emitted as `swipe_<fingers>_<left|right|up|down>` at the moment
   the threshold is crossed; later motion in the same sequence fires nothing.

A finger lifted mid-swipe before the threshold cancels the swipe for that sequence
because the contact count drops below `swipe_min_fingers`.

### Action names

`Config.load` validates every `[actions]` key against
`^(?:(?:double|triple)_tap_(?:[1-9]|10)|swipe_(?:[1-9]|10)_(?:left|right|up|down))$`.
Changing `swipe_min_fingers` changes the gesture names the engine emits; only the
binding with the matching finger count will fire.

## Configuration pipeline

- Path: `$XDG_CONFIG_HOME/magic-mouse-gestures/config.toml` (default
  `~/.config/magic-mouse-gestures/config.toml`). A missing file yields all
  defaults; a malformed file causes exit code `2` with a message naming the file.
- `Config.load` parses TOML with `tomllib`, validates action names and key tokens
  (`<code>:<1|0>` pairs), fills missing values from defaults, and validates every
  threshold with `check_ranges` against `TUNING_RANGES` and `key_delay_ms` against
  `0..200`.
- `settings.render` writes the whole documented file (comments included) from a
  `Settings` object; `settings.save` validates through `Config.load`, writes a
  timestamped backup (`config.toml.bak-YYYYmmdd-HHMMSS`), replaces the file
  atomically and restarts the service, confirming it is `active`.
- An explicit `vendor`/`product` override is preserved through load → render →
  save, so the configurator never silently drops a pinned model.

## Main loop and reconnection

`cli.run`:

1. Loads the configuration (exit `2` on invalid config).
2. Finds the mouse; if none is present, prints `Magic Mouse not found (...)` with
   the list of devices seen and exits `3`.
3. Creates a `GestureEngine` and a `Dispatcher`.
4. Reads events forever: on each recognised gesture, `Dispatcher.fire(kind)`.
5. If the device disappears (`OSError`, e.g. Bluetooth sleep), logs
   `device lost (...); waiting for the mouse to come back`, resets the engine, and
   polls `find_device` every 2 s (logging every 15 attempts) until it returns.
   The systemd unit has `StartLimitIntervalSec=0` so a reconnect is always picked
   up; no process restart is needed.

`Dispatcher.fire`:

- Empty binding → silently do nothing (gesture is recognised, no keys pressed).
- Otherwise runs `ydotool key -d <key_delay_ms> <tokens...>` with a 5 s timeout.
- Logs once if `ydotool` is missing or if the error mentions the socket (meaning
  `ydotoold` is not running) instead of spamming on every gesture.
- `--dry-run` prints the command without executing it.

## Configurator

`app.py` is a libadwaita window with an `Adw.ViewStack` of four pages:

- **Gestures**: edits `[actions]`; key capture translates a modifier+key
  combination into ydotool codes; `find_conflicts` warns when two gestures use the
  same combination; a test button presses the bound combination through the real
  dispatcher.
- **Sensitivity**: edits `[tuning]` and `key_delay_ms` using the metadata in
  `settings.KNOBS` (range, default, when to raise/lower).
- **Calibrate**: starts a thread that opens the mouse read-only while the daemon
  keeps running, feeds a separate `GestureEngine`, and shows finger count, travel
  against the current threshold, contact duration and the gesture the current
  settings would recognise.
- **Status**: service and `ydotoold` state, config path, backup list, language,
  tracked mouse mode (`any Apple Magic Mouse` or pinned ids), and the last log
  lines from the user journal.

All writes are validated with the same `Config.load` the daemon uses, and a
failed service restart is reported as failure.

## Security model

- **Least privilege by default**: `install.sh` installs a udev rule that grants
  `uaccess` ACLs to the active seat user for
  - input nodes with `ID_INPUT_MOUSE=1` and product ids of Magic Mouse models
    (`05ac:030d`, `05ac:0269`, `05ac:0323`, `004c:0269`, `004c:0323`), and
  - `/dev/uinput` (needed by `ydotoold`).
  No group membership is added without an interactive prompt.
- **Blast radius**: the ACLs are seat-scoped and disappear when the rule is
  removed. The project never adds the user to the `input` group by default, since
  that grants read access to every input device including keyboards.
- **Fallback ladder** for `/dev/uinput`: udev `uaccess` → session `setfacl` (lost
  on reboot, re-run the installer) → interactive prompt before adding the user to
  group `input`, with the keylogger risk stated.
- **Read-only device access**: the daemon never grabs or consumes input events and
  cannot suppress or alter pointer/scroll behaviour.
- **`ydotoold` runs as a user service** whose socket is in `$XDG_RUNTIME_DIR`, so
  only the logged-in user can drive it.
- **`uninstall.sh` reverses only recorded changes**: it reads `install-state` in
  the config directory, restores a pre-existing `hid-magicmouse.conf` backup when
  present, and never removes group membership silently.

## Installation artefacts

| Path | Purpose |
| --- | --- |
| `~/.local/bin/mmgest`, `~/.local/bin/mmgest-config` | symlinks to `bin/` in the repository |
| `/etc/udev/rules.d/60-magic-mouse-gestures.rules` | uaccess ACLs for Magic Mouse models and `/dev/uinput` |
| `/etc/modprobe.d/hid-magicmouse.conf` | `scroll_speed` / `scroll_acceleration` options |
| `~/.config/magic-mouse-gestures/config.toml` | user configuration (created from `config/config.toml` if absent) |
| `~/.config/magic-mouse-gestures/install-state` | what the installer changed, for `uninstall.sh` |
| `~/.config/systemd/user/mmgest.service` | daemon unit, `Documentation=` rewritten to the repo README |
| `~/.local/share/applications/org.mmgest.MmgestConfig.desktop` | configurator launcher |
| `~/.local/share/icons/hicolor/scalable/apps/org.mmgest.MmgestConfig.svg` | configurator icon |
