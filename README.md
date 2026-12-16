# mmgest — Magic Mouse gestures for Linux

[![tests](https://github.com/mjcampan/magic-mouse-gestures-linux/actions/workflows/tests.yml/badge.svg)](https://github.com/mjcampan/magic-mouse-gestures-linux/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

macOS-style gestures for **Apple Magic Mouse** on Linux/Wayland, where libinput
and Mutter expose the device as a plain mouse and never produce gesture events.

`mmgest` is a small userspace daemon plus a GTK4/libadwaita configurator:

- **double tap** with 1 finger → GNOME overview
- **double tap** with 2 fingers → application grid
- **triple tap** (bindable, e.g. 1 finger or 3 fingers) → any keys you choose
- **3-finger swipe** left / right → next / previous workspace
- pointer motion, clicks and two-finger scroll stay with the kernel driver
  (the daemon never grabs the device, so normal mouse use is untouched)

## Supported models

| Model | USB / Bluetooth id |
| --- | --- |
| Magic Mouse 1st gen (A1296) | `05ac:030d` |
| Magic Mouse 2 | `05ac:0269` / `004c:0269` |
| Magic Mouse 2 USB-C (A2565) | `05ac:0323` / `004c:0323` |

Every Apple Magic Mouse is detected automatically (Apple USB vendor id `05ac` or
Apple Bluetooth company id `004c`, protocol-B multitouch surface and pointer
axes). An explicit `vendor`/`product` pair in the configuration still pins one
model. Apple keyboards and Magic Trackpads are never matched.

## Requirements

- Linux with the `hid_magicmouse` kernel driver (kernel 5.15+ for the Magic
  Mouse 2, 6.16+ for the 2024 USB-C model)
- Python 3.11+ (for `tomllib`)
- `python3-evdev`, `ydotool`, `acl`, and — for the configurator — GTK4,
  libadwaita and PyGObject
- A Wayland session. GNOME is the tested desktop; other compositors are
  experimental because the default shortcuts are GNOME's.

## Install

```bash
git clone https://github.com/mjcampan/magic-mouse-gestures-linux.git
cd mmgest
./install.sh
```

Run it as your own user; it asks for sudo only for the steps that need root and
is idempotent. `apt-get`, `dnf`, `pacman` and `zypper` are auto-detected to
install the dependencies. What it does:

1. installs `ydotool`, `python3-evdev`, `acl` and the GTK4/libadwaita runtime for
   the configurator;
2. installs `/etc/udev/rules.d/60-magic-mouse-gestures.rules`, which grants the
   active session user (`uaccess` ACL) read access to **Magic Mouse models only**
   by product id (`030d`, `0269`, `0323`; Apple USB `05ac` / Bluetooth `004c`);
3. grants `/dev/uinput` access to `ydotoold` with another `uaccess` ACL, without
   adding you to any group (see [Security notes](#security-notes));
4. installs `/etc/modprobe.d/hid-magicmouse.conf` and applies the scroll
   parameters live through `/sys/module/hid_magicmouse/parameters/`;
5. symlinks `~/.local/bin/mmgest` and `~/.local/bin/mmgest-config`, installs the
   desktop entry and icon, and creates the default config;
6. enables the `ydotool` and `mmgest` systemd **user** services.

After installing, open **Magic Mouse** from the GNOME application grid (or run
`mmgest-config`) to tune thresholds and test gestures.

### If you move this repository

`install.sh` creates **absolute** symlinks into the repository:

```
~/.local/bin/mmgest        -> <repo>/bin/mmgest
~/.local/bin/mmgest-config -> <repo>/bin/mmgest-config
```

Moving the folder leaves both dangling, and `mmgest.service` then fails with
`status=203/EXEC` in a restart loop (it retries every 10 s and looks identical to
the "mouse switched off" state, so the cause is easy to miss).

Re-run `./install.sh` from the new location — it is idempotent and recomputes
every path. Verify with `systemctl --user show mmgest -p ExecMainStatus`: `203`
means the symlink is still broken; any other value means the daemon ran — status
`3` (`Magic Mouse not found`) is **expected** while the mouse is switched off.

## How it works

```
Magic Mouse touch surface
        │ protocol-B multitouch (ABS_MT_*), REL_X/Y, REL_WHEEL
        ▼
hid_magicmouse (kernel)  ── pointer + scroll keep working, device is NOT grabbed
        │
        ▼  /dev/input/eventN (uaccess ACL)
reader.py (evdev, read-only)
        │ normalised TouchEvent (0..1 surface)
        ▼
gestures.py (pure state machine: taps, double taps, swipes)
        │ Gesture(kind, fingers)
        ▼
dispatch.py ── ydotool key -d 12 <codes> ── ydotoold ── /dev/uinput ── compositor
        │
        ▼
config.toml bindings ([actions]) + tuning ([tuning])
```

Why a daemon is needed: in the kernel `hid_magicmouse` already translates one
finger into pointer motion and two fingers into a scroll wheel, and the device has
no `BTN_TOOL_FINGER`/`BTN_TOUCH`, so libinput and Mutter classify it as a pointer,
not a touchpad. No swipe or pinch events are ever emitted, and no GNOME extension
can see them. `mmgest` reads the touch surface without grabbing it, recognises the
gestures the driver does not produce, and dispatches them as key presses through
`/dev/uinput` (`ydotool`), which works regardless of the compositor's own gesture
protocols.

For the full design see [docs/architecture.md](docs/architecture.md).

## Gestures

| Gesture | Default action |
| --- | --- |
| double tap, 1 finger | GNOME overview (`Super`) |
| double tap, 2 fingers | application grid (`Super+A`) |
| triple tap, any finger count | bindable (`triple_tap_1`, `triple_tap_2`, ...), unbound by default |
| 3-finger swipe left | next workspace (`Super+Page_Down`) |
| 3-finger swipe right | previous workspace (`Super+Page_Up`) |
| 3-finger swipe up / down | recognised but unbound |
| two-finger scroll, one-finger pointer, clicks | unchanged (kernel driver) |

Vertical swipes are deliberately unbound: a stray third contact during a normal
two-finger scroll can produce one, and the original `Super+D` ("show desktop")
binding made an accidental scroll change the desktop. Bind them in `config.toml`
if you want them.

All bindings live in `~/.config/magic-mouse-gestures/config.toml` as raw key codes
(ydotool's `code:pressed` form), so they are easy to change — including to
keystrokes an application understands (for example `106:1 106:0` = `KEY_RIGHT`).
Everything is documented in [docs/configuration.md](docs/configuration.md).

## The configurator app

`mmgest-config` is a GTK4/libadwaita window (also in the GNOME application grid as
**Magic Mouse**) with four pages:

| Page | What it does |
| --- | --- |
| Gestures | Lists every binding, captures a key combination instead of typing codes, unbinds a gesture, adds a finger count or direction, presses a gesture to test it, and warns when two gestures fight over the same combination. |
| Sensitivity | One slider or spin button per threshold, with the valid range, the default and when to raise or lower it. |
| Calibrate | Reads the mouse read-only while the daemon keeps running and shows finger count, travel against the current threshold, contact duration and which gesture the current settings would recognise. |
| Status | Service and dispatcher state, config path, recent backups, the active interface language and the last log lines. |

Applying writes the file through the daemon's own validation (`Config.load`), keeps
a timestamped backup (`config.toml.bak-YYYYmmdd-HHMMSS`), replaces the file
atomically and restarts the user service, reporting success only when it is really
`active`. The menu offers *Reset to defaults*, *Restore last backup* and *Edit file
manually*. Nothing outside `~/.config/magic-mouse-gestures/` is written, and the
udev rule and module parameters are never touched.

### Language

The interface ships in English (source strings) and Spanish (`mmgest.i18n`). The
language follows the session locale (`LC_ALL`, `LC_MESSAGES`, `LANG`), so a
`es_*` desktop starts in Spanish, and `MMGEST_LANG=en` or `MMGEST_LANG=es`
overrides it. The active language is shown on the Status page, and a test fails
when a knob or gesture string has no Spanish translation, so adding a setting
cannot silently leave the UI half translated.

The generated `config.toml` stays in English on purpose: changing the interface
language must not rewrite the user's file (and churn a backup) on the next save.

The app holds no logic of its own: `mmgest.settings` (no GUI import) owns the knob
metadata, the key-code tables, the conflict detection and the file writer, which is
why it is covered by tests and why a terminal frontend remains possible.

## Command line

```bash
mmgest                     # run the daemon (normally started by systemd)
mmgest --debug --dry-run   # log every touch event and gesture, press no keys
mmgest --list-devices      # list input devices and their capabilities
mmgest --config PATH       # use another configuration file
mmgest --version
```

`--list-devices` prints each readable input node with its vendor/product ids and
whether it exposes protocol-B multitouch. If it prints nothing, the session user
cannot read `/dev/input` — see [docs/troubleshooting.md](docs/troubleshooting.md).

## Configuration

```toml
# ~/.config/magic-mouse-gestures/config.toml — anything you leave out uses its default
[device]
# vendor = 0x05ac        # uncomment both to pin one model; by default any Magic Mouse matches
# product = 0x030d
key_delay_ms = 12

[tuning]
swipe_min_fingers = 3
swipe_threshold = 0.15

[actions]
double_tap_1 = "125:1 125:0"        # Super -> overview
double_tap_2 = "125:1 30:1 30:0 125:0"
swipe_3_left = "125:1 109:1 109:0 125:0"
swipe_3_right = "125:1 104:1 104:0 125:0"
```

Every key, threshold, range and gesture name is in
[docs/configuration.md](docs/configuration.md). After editing, run
`systemctl --user restart mmgest.service`.

## Tuning sensitivity

All thresholds live in `[tuning]`, in normalized 0..1 surface units, so they do
not depend on the absolute ranges the device reports:

| Knob | Raise it when | Lower it when |
| --- | --- | --- |
| `tap_max_travel` | taps get dropped | a small movement fires as a tap |
| `tap_max_ms` | slow taps are ignored | long touches count as taps |
| `double_tap_gap_ms` | your double taps are slow | two separate taps trigger |
| `swipe_threshold` | swipes fire while scrolling | swipes feel unresponsive |
| `swipe_axis_ratio` | diagonal moves fire as swipes | near-horizontal swipes miss |
| `swipe_arm_window_ms` | three fingers land slowly | a stray contact during a scroll becomes a swipe |
| `key_delay_ms` (`[device]`) | an app misses the shortcut | — |

Measured on this hardware: real taps travel 0.003–0.004 against a 0.035 limit,
and with fingers down the driver never went silent for more than 203 ms, so the
defaults have roughly ten times the margin.

Scroll feel (Tier 0) is a kernel module parameter, not part of the daemon:

```bash
# live, no replug; persist in /etc/modprobe.d/hid-magicmouse.conf
echo 45 | sudo tee /sys/module/hid_magicmouse/parameters/scroll_speed
echo Y  | sudo tee /sys/module/hid_magicmouse/parameters/scroll_acceleration
```

## Security notes

The installer never adds you to a group unless you explicitly say yes. It tries
these steps in order for `/dev/uinput`, stopping at the first that works:

1. **udev `uaccess` ACL** (the default outcome). The project rule tags both the
   Magic Mouse models and `/dev/uinput` with `uaccess`, and `73-seat-late.rules`
   turns those tags into ACLs for the user of the active seat. That builtin falls
   back to the default seat, so it works for a seatless misc device like
   `/dev/uinput`. Blast radius: one ACL on the mouse node plus one on
   `/dev/uinput`, both scoped to the seat and both dropped when the rule is
   removed.
2. **Session ACL** (`setfacl`) if step 1 does not materialise. Same access, but it
   lives on the devtmpfs inode: re-run `./install.sh` after a reboot.
3. **Group `input`**, only after an interactive prompt that states the cost. That
   group grants read access to *every* input device on the machine, keyboard
   included, which is a keylogger. `ydotoold` has no privilege-dropping options,
   so this is the fallback of last resort, and `uninstall.sh` never removes a
   group membership silently — it prints the command instead.

`ydotoold` runs as a **user** service, so its socket lives in
`$XDG_RUNTIME_DIR` and no other user can drive it. `install.sh` records what it
changed in `~/.config/magic-mouse-gestures/install-state`, so `uninstall.sh` only
undoes its own work (including restoring a pre-existing
`/etc/modprobe.d/hid-magicmouse.conf` from `.mmgest-backup`).

The udev rule grants access **only** to the Magic Mouse product ids listed above,
never to every Apple-vendor input device: Apple keyboards and Magic Trackpads stay
unexposed. The daemon also never grabs the device (`EVIOCGRAB`), so it cannot
intercept or block normal mouse input.

## Limitations

- Pinch/zoom and two-finger "swipe to navigate history" are **not** possible in
  this design: the kernel driver has already turned two-finger motion into wheel
  events before userspace can see it. Getting those requires grabbing the device
  (`EVIOCGRAB`) and re-emitting pointer and scroll through `uinput` — a full
  userspace driver, deliberately out of scope here.
- A three-finger swipe may also scroll the focused window if the driver reports
  wheel events for three fingers; it cannot be suppressed without the grab.
- A two-finger scroll that gains a third finger within `swipe_arm_window_ms` can
  still be read as a swipe, which is why vertical swipes ship unbound.
- Gestures are reported once per touch sequence, not as continuous progress, so
  there is no follow-the-finger animation.
- Only Wayland/GNOME is tested; other compositors may need different default
  bindings (the daemon itself dispatches through `/dev/uinput` and is not tied to
  a compositor).

## Uninstall

```bash
./uninstall.sh            # keeps your config
./uninstall.sh --purge    # also removes ~/.config/magic-mouse-gestures
```

To enable ydotoold's access before your next login, or after a reboot that used
the ACL fallback, just run `./install.sh` again: it is idempotent.

## Development and tests

```bash
git clone https://github.com/mjcampan/magic-mouse-gestures-linux.git
cd mmgest
python3 -m unittest discover -s tests -v
```

The gesture engine is pure and hardware-free, and so is the configuration layer.
`tests/test_settings.py` pins the key-code translation, conflict detection, the
rendered file, the backup/restore cycle and that an out-of-range or malformed value
is refused without touching the file. `tests/test_gestures.py` pins the happy
paths, `tests/test_regressions.py` pins the false positives and false negatives
found by independent verification (a drag after lifting two of three fingers, a
scroll with a stray third contact, taps split across slots, a resting finger
during a double tap, stray events for unknown slots), `tests/test_devices.py`
pins device matching across Apple Magic Mouse models and the call-site contract,
and `tests/test_dispatch.py` pins that an unbound gesture presses nothing. The
installer, the udev rule and the systemd services are verified by running
`./install.sh` on a real session.

Project layout:

```
bin/                 launchers installed as ~/.local/bin/mmgest and mmgest-config
config/              udev rule, modprobe conf, default config.toml
data/                desktop entry and icon for the configurator
docs/                architecture, configuration reference, troubleshooting
src/mmgest/          daemon + configurator (see docs/architecture.md for the module map)
systemd/             user units installed by install.sh
tests/               unittest suite (no hardware required)
install.sh           idempotent installer; uninstall.sh reverses only its own changes
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow.

## Troubleshooting

Quick checks:

```bash
systemctl --user status mmgest          # service state
journalctl --user -u mmgest -f          # live log
mmgest --list-devices                   # is the mouse readable?
mmgest --debug --dry-run                # touch events and recognised gestures
```

Common causes: the mouse is off or Bluetooth dropped (the daemon retries every 2 s
and logs "still waiting for the mouse"), the udev rule is missing (no ACL on the
event node), or `ydotoold` is not running (gestures are recognised but no keys are
pressed). Full diagnostic flow in
[docs/troubleshooting.md](docs/troubleshooting.md).

## License

MIT — see [LICENSE](LICENSE). "Magic Mouse" is an Apple trademark, used here only
to describe the hardware this project works with; this project is not affiliated
with or endorsed by Apple Inc.
