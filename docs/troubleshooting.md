# Troubleshooting

Start with these four commands:

```bash
systemctl --user status mmgest.service        # is the daemon running?
journalctl --user -u mmgest.service -f        # live log (also shows recognitions)
mmgest --list-devices                         # is the mouse readable by your user?
mmgest --debug --dry-run                      # raw touch events and would-be dispatch
```

`mmgest --debug --dry-run` prints every `touch down/move/up` event and every
recognised gesture with the `ydotool` command it would run, without pressing any
key. Use it to separate "recognition" problems from "dispatch" problems.

## The daemon logs "still waiting for the mouse"

`mmgest` retries every 2 s and logs every 15 attempts while the mouse is not
available.

1. Check the mouse is on and connected:
   ```bash
   bluetoothctl devices Connected
   bluetoothctl connect <MAC>
   ```
2. Check the device appears and is readable:
   ```bash
   mmgest --list-devices
   ```
   You should see an entry with `vendor 05ac` or `vendor 004c` and
   `multitouch=yes`.
3. If `--list-devices` prints **nothing at all**, the session user cannot open
   `/dev/input/event*` nodes. That usually means the udev rule is missing or was
   not applied:
   ```bash
   ls -l /etc/udev/rules.d/60-magic-mouse-gestures.rules
   getfacl /dev/input/eventN | grep "$USER"     # replace eventN with your mouse node
   sudo udevadm control --reload-rules
   sudo udevadm trigger --subsystem-match=input --action=change
   ```
   Re-running `./install.sh` recomputes the rule and symlinks and is idempotent.
4. If the device shows up with `multitouch=no`, the kernel driver
   `hid_magicmouse` is not bound to it (check `modinfo hid_magicmouse` and your
   kernel version: 5.15+ for Magic Mouse 2, 6.16+ for the USB-C model).
5. If the log says `Magic Mouse not found (...)` with the list of devices seen,
   compare the ids with `[device]` in your config: an explicit `vendor`/`product`
   pins one model and rejects the others. Comment both lines to accept any Magic
   Mouse.
6. If the log says `no input devices could be enumerated`, the process cannot read
   any `/dev/input` node (see point 3). `python-evdev` hides unreadable nodes.

Expected while the mouse is switched off: the service keeps retrying
(`status=3`, `Magic Mouse not found`) and picks the mouse up when it reconnects.
The systemd unit sets `StartLimitIntervalSec=0`, so it will never give up.

## Service fails with `status=203/EXEC`

The launcher symlinks in `~/.local/bin` are dangling because the repository moved.
`install.sh` creates absolute symlinks; re-run `./install.sh` from the new
location, or fix the links manually (see the README section "If you move this
repository"). Verify:

```bash
systemctl --user show mmgest -p ExecMainStatus   # 203 means broken symlink
```

## Gestures are recognised but no keys are pressed

The gesture engine works (`--debug --dry-run` shows `gesture ...` and
`[dry-run] ydotool ...`), but key dispatch fails.

1. Is `ydotoold` running?
   ```bash
   systemctl --user status ydotool.service
   systemctl --user enable --now ydotool.service
   ```
2. Can `ydotoold` write to `/dev/uinput`?
   ```bash
   ls -l /dev/uinput
   getfacl /dev/uinput | grep "$USER"
   ```
   The udev rule adds a `uaccess` ACL. If it did not apply, re-run `./install.sh`
   (it falls back to a session `setfacl`, or asks before adding you to group
   `input`).
3. Test a combination directly:
   ```bash
   ydotool key -d 12 125:1 30:1 30:0 125:0
   ```
4. Check the binding is not empty: an empty string in `[actions]` means
   "recognised, but do nothing" (`double_tap_1 = ""`).
5. If the log says `no action configured for ...`, the gesture has no entry in
   `[actions]` (for example after changing `swipe_min_fingers` to 2 you must bind
   `swipe_2_*`, not `swipe_3_*`).

## Gestures misfire or are hard to trigger

Use the **Calibrate** page in `mmgest-config`, or `mmgest --debug --dry-run`, then
tune `[tuning]` (see [configuration.md](configuration.md)):

- **Double taps work in the configurator test but not with the mouse**: lower
  `swipe_threshold`? no — check `tap_max_travel` (raise if taps are dropped) and
  `double_tap_gap_ms` (raise if your double taps are slow).
- **Scrolling fires swipes**: raise `swipe_threshold`, raise `swipe_axis_ratio`,
  or lower `swipe_arm_window_ms` so a third finger must land faster. Keep vertical
  swipes unbound (`swipe_3_up/down = ""`) as shipped.
- **Two-finger scroll reads as a three-finger swipe**: the third contact landed
  within the arm window — lower `swipe_arm_window_ms`.
- **Gestures stop after the mouse sleeps**: the engine clears stale contacts after
  `contact_timeout_ms`; lower it if you see `cleared stale contacts` in the log.
- **Gestures lag behind the hand**: lower `key_delay_ms` (for example to 6 ms) if
  your applications accept it; the default 12 ms leaves room for slow apps.

## The mouse scrolls too slow or too fast

This is the kernel module, not the daemon:

```bash
cat /sys/module/hid_magicmouse/parameters/scroll_speed
echo 45 | sudo tee /sys/module/hid_magicmouse/parameters/scroll_speed
echo Y  | sudo tee /sys/module/hid_magicmouse/parameters/scroll_acceleration
```

`install.sh` persists the values in `/etc/modprobe.d/hid-magicmouse.conf` (set them
at install time with `SCROLL_SPEED=45 SCROLL_ACCELERATION=Y ./install.sh`).

## The configurator does not open or crashes

- Run `mmgest-config` from a terminal to see the traceback.
- It needs GTK4, libadwaita and PyGObject. On Debian/Ubuntu:
  `python3-gi gir1.2-gtk-4.0 gir1.2-adw-1`; Fedora: `python3-gobject gtk4
  libadwaita`. `install.sh` installs them when the package manager is recognised.
- The configurator uses the same config validation as the daemon: an invalid
  `config.toml` shows the parser error and refuses to save. Fix or delete the
  offending file (a `config.toml.bak-*` copy is kept on every save).

## Works only in GNOME? / Does it work on KDE or other compositors?

The daemon reads `/dev/input` and dispatches key codes through `/dev/uinput`
(`ydotool`), which is compositor-independent. The default bindings use GNOME
shortcuts (`Super`, `Super+A`, `Super+Page_Up/Page_Down`); bind your compositor's
shortcuts in `[actions]` if it uses different ones. Only GNOME/Wayland has been
tested.

## Which mouse nodes and ids are in use?

```bash
mmgest --list-devices
udevadm info /dev/input/eventN | grep -E 'ID_INPUT_MOUSE|ID_BUS|DEVPATH'
```

Supported ids: Magic Mouse 1st gen `05ac:030d`, Magic Mouse 2 `05ac:0269` /
`004c:0269`, Magic Mouse 2 USB-C `05ac:0323` / `004c:0323`. The udev rule grants
`uaccess` only to those product ids (and `/dev/uinput`), never to every Apple
input device.

## Collecting information for a bug report

```bash
mmgest --list-devices
systemctl --user status mmgest.service ydotool.service --no-pager
journalctl --user -u mmgest.service -n 60 --no-pager
uname -r; echo "$XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP"
sed -n '1,60p' ~/.config/magic-mouse-gestures/config.toml
```
