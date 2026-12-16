# Magic Mouse gestures for GNOME/Wayland

macOS-style gestures for **Apple Magic Mice** on a Wayland session, where libinput
and Mutter expose the device as a plain mouse and never produce gesture events.

## Supported models

| Model | USB / Bluetooth id |
| --- | --- |
| Magic Mouse 1st gen (A1296) | `05ac:030d` |
| Magic Mouse 2 | `05ac:0269` / `004c:0269` |
| Magic Mouse 2 USB-C (A2565) | `05ac:0323` / `004c:0323` |

Requirements: Linux with the `hid_magicmouse` kernel driver (kernel 5.15+ for the
Magic Mouse 2, 6.16+ for the 2024 USB-C model), Python 3.11+ (for `tomllib`), and
a Wayland session. GNOME is the tested desktop; other compositors are experimental
because the default shortcuts are GNOME's.

## Why a daemon is needed

| Layer | State on Linux |
| --- | --- |
| Hardware | The mouse has a real multitouch surface. |
| Kernel | `hid_magicmouse` binds to it and exposes protocol-B multitouch (`ABS_MT_SLOT`, `ABS_MT_TRACKING_ID`, `ABS_MT_POSITION_X/Y`) next to `REL_X/Y` and `REL_WHEEL`. It translates **one finger into pointer motion** and **two fingers into a scroll wheel**. |
| libinput / Mutter | The device has no `BTN_TOOL_FINGER`/`BTN_TOUCH`, so it is classified as a pointer, not a touchpad. No swipe/pinch events are ever emitted, and no GNOME extension can see them. |
| Userspace | This daemon reads the touch surface without grabbing it, recognises the gestures the driver does not produce, and dispatches them as key presses. |

Because the kernel driver keeps driving the pointer, pointer motion, clicks and
two-finger scrolling keep working exactly as before while the daemon runs.

## What you get

| Gesture | Action |
| --- | --- |
| double tap, 1 finger | GNOME overview |
| double tap, 2 fingers | application grid |
| 3-finger swipe left / right | next / previous workspace |
| 3-finger swipe up / down | recognised but **unbound** by default (see below) |
| 2-finger scroll, 1-finger pointer, clicks | unchanged (kernel driver) |

Vertical swipes are deliberately unbound: a stray third contact during a normal
two-finger scroll can produce one, and the original `Super+D` ("show desktop")
binding made an accidental scroll change the desktop. Bind them in `config.toml`
if you want them.

All bindings live in `~/.config/magic-mouse-gestures/config.toml` as raw key codes,
so they are easy to change — including to keystrokes an application understands
(for example `106:1 106:0` = `KEY_RIGHT`).

## Install

```bash
git clone https://github.com/<owner>/mmgest.git
cd mmgest
./install.sh
```

Run it as your own user; it asks for sudo only for the steps that need root. It is
idempotent. What it does:

1. installs `ydotool`, `python3-evdev`, `acl` and the GTK4/libadwaita runtime for
   the configurator (`apt-get`, `dnf`, `pacman` and `zypper` are auto-detected);
2. installs `/etc/udev/rules.d/60-magic-mouse-gestures.rules`, which grants the
   active session user (`uaccess` ACL) read access to **Magic Mouse models only**
   by product id (`030d`, `0269`, `0323`; Apple USB `05ac` / Bluetooth `004c`);
3. grants `/dev/uinput` access to `ydotoold` with another `uaccess` ACL, and
   without adding you to any group (see Security notes for the fallback ladder);
4. installs `/etc/modprobe.d/hid-magicmouse.conf` and applies the scroll
   parameters live through `/sys/module/hid_magicmouse/parameters/`;
5. symlinks `~/.local/bin/mmgest` and `~/.local/bin/mmgest-config`, installs the
   desktop entry and icon, and creates the default config;
6. enables the `ydotool` and `mmgest` systemd **user** services.

### If you move this repository

`install.sh` creates **absolute** symlinks into the repository:

```
~/.local/bin/mmgest        -> <repo>/bin/mmgest
~/.local/bin/mmgest-config -> <repo>/bin/mmgest-config
```

Moving the folder leaves both dangling, and `mmgest.service` then fails with
`status=203/EXEC` in a restart loop (it retries every 10 s and looks identical to
the "mouse switched off" state, so the cause is easy to miss).

Re-run `./install.sh` from the new location — it is idempotent and recomputes every
path. If `sudo` is not available, fix only the links and the unit's
`Documentation=` path:

```bash
REPO=/ruta/nueva/al/repo
ln -sfn "$REPO/bin/mmgest"        ~/.local/bin/mmgest
ln -sfn "$REPO/bin/mmgest-config" ~/.local/bin/mmgest-config
sed -i "s#Documentation=file:.*#Documentation=file:$REPO/README.md#" \
    ~/.config/systemd/user/mmgest.service
systemctl --user daemon-reload
systemctl --user restart mmgest.service
```

Verify with:

```bash
systemctl --user show mmgest -p ExecMainStatus
```

`ExecMainStatus=203` means the symlink is still broken. Any other value means the
daemon ran — status `3` (`Magic Mouse not found`) is **expected** while the mouse is
switched off, because the unit is designed to retry until it reconnects.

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

## Verify

```bash
systemctl --user status mmgest
journalctl --user -u mmgest -f
mmgest --debug --dry-run    # every touch event and recognised gesture, no key presses
mmgest --list-devices       # confirm the Magic Mouse shows vendor 05ac or 004c and multitouch=yes
```

## Changing the fingers per gesture

Gesture names carry their finger count: `double_tap_<fingers>` and
`swipe_<fingers>_<left|right|up|down>`. So the finger count is configured in two
places, both in `config.toml`:

1. `[tuning] swipe_min_fingers` sets how many fingers a horizontal/vertical swipe
   needs. With `2` the engine emits `swipe_2_left` / `swipe_2_right`; with `4`,
   `swipe_4_left` / `swipe_4_right`.
2. `[actions]` binds that exact name. A name with a finger count you did not
   configure is simply never emitted, and a malformed name or malformed key code
   is rejected at startup with a message naming the file.

Examples:

```toml
[tuning]
swipe_min_fingers = 2

[actions]
swipe_2_left  = "105:1 105:0"   # KEY_LEFT  -> page back
swipe_2_right = "106:1 106:0"   # KEY_RIGHT -> page forward
double_tap_3  = "125:1 32:1 32:0 125:0"   # Super+D, three-finger double tap
double_tap_2  = ""              # recognised, does nothing
```

Then `systemctl --user restart mmgest`. Verify with `mmgest --debug --dry-run`,
which prints every recognised gesture plus the dispatch it would perform.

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

Measured on this hardware: real taps travel 0.003-0.004 against a 0.035 limit,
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

1. **udev `uaccess` ACL** (the default outcome). The project rule tags both this
   mouse and `/dev/uinput` with `uaccess`, and `73-seat-late.rules` turns those
   tags into ACLs for the user of the active seat. That builtin falls back to the
   default seat, so it works for a seatless misc device like `/dev/uinput`. Blast
   radius: one ACL on this mouse node plus one on `/dev/uinput`, both scoped to
   the seat and both dropped when the rule is removed.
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

## Uninstall

```bash
./uninstall.sh            # keeps your config
./uninstall.sh --purge    # also removes ~/.config/magic-mouse-gestures
```

To enable ydotoold's access before your next login, or after a reboot that used
the ACL fallback, just run `./install.sh` again: it is idempotent.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The gesture engine is pure and hardware-free, and so is the configuration layer.
`tests/test_settings.py` pins the key-code translation, conflict detection, the
rendered file, the backup/restore cycle and that an out-of-range or malformed value
is refused without touching the file. `tests/test_gestures.py` pins the happy
paths, `tests/test_regressions.py` pins the false positives and false negatives
found by independent verification (a drag after lifting two of three
fingers, a scroll with a stray third contact, taps split across slots, a resting
finger during a double tap, stray events for unknown slots), and
`tests/test_dispatch.py` pins that an unbound gesture presses nothing. The
installer, the udev rule and the systemd services are verified by running
`./install.sh` on a real session.

## License

MIT — see [LICENSE](LICENSE).
