# Configuration reference

The daemon and the configurator share one TOML file:

```
${XDG_CONFIG_HOME:-~/.config}/magic-mouse-gestures/config.toml
```

Anything left out keeps its built-in default, so a two-line file is valid. After
editing by hand, run `systemctl --user restart mmgest.service` (or use
`mmgest-config`, which saves, validates and restarts atomically). The configurator
keeps a timestamped backup `config.toml.bak-YYYYmmdd-HHMMSS` next to the file.

A malformed file stops the daemon with exit code `2` and a message naming the file
and the offending field; the configurator refuses to save it.

## `[device]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `vendor` | int (hex or decimal) | unset | Optional Apple vendor id. With `product`, pins one model instead of accepting every Magic Mouse. `0x05ac` is Apple's USB vendor id; `0x004c` is Apple's Bluetooth SIG company id. |
| `product` | int | unset | Optional product id. Known Magic Mouse ids: `0x030d` (1st gen), `0x0269` (Magic Mouse 2), `0x0323` (Magic Mouse 2 USB-C). |
| `key_delay_ms` | int, `0..200` | `12` | Delay between synthetic key events passed to `ydotool key -d`. Raise it (20–30 ms) when an application misses the shortcut; lower it for snappier dispatch. |

By default (`vendor` and `product` unset) the daemon accepts any Apple Magic Mouse:
vendor `05ac` or `004c` with protocol-B multitouch (`ABS_MT_POSITION_X/Y`) and
pointer axes (`REL_X/Y`). Apple keyboards and Magic Trackpads are excluded.

If you pin only one half, the other half is a wildcard: `vendor = 0x004c` accepts
any Apple Bluetooth device with multitouch and pointer axes; `product = 0x0269`
accepts product `0269` from any vendor. Pin both to target a single model.

## `[tuning]`

Thresholds are expressed in normalized `0..1` surface units (and milliseconds), so
they do not depend on the absolute coordinate range the device reports.

| Key | Range | Default | Meaning | Raise it when | Lower it when |
| --- | --- | --- | --- | --- | --- |
| `tap_max_ms` | `40..600` | `220` | Maximum contact duration for a tap. | slow taps are ignored | long touches count as taps |
| `tap_max_travel` | `0.005..0.2` | `0.035` | Maximum travel from the origin for a tap. | taps are being dropped | a small movement counts as a tap |
| `double_tap_gap_ms` | `100..1200` | `400` | Maximum gap between the end of the first tap and the start of the second. | your double taps are slow | two separate taps trigger |
| `tap_group_ms` | `10..300` | `60` | Contacts lifting within this window form one tap group (e.g. both fingers of a two-finger tap). | both fingers of a two-finger tap should count as one | fingers lifting apart split a tap |
| `contact_timeout_ms` | `300..30000` | `2000` | With contacts tracked, a silence longer than this means an `UP` was lost; the engine resets instead of staying stuck. | the mouse sleeps mid-touch often | gestures stop after a silent gap |
| `swipe_min_fingers` | `2..6` | `3` | Number of fingers required for a swipe. Also changes the gesture names: with `3` the engine emits `swipe_3_*`, with `2` it emits `swipe_2_*`. | swipes are hard to trigger | you want swipes with fewer fingers |
| `swipe_threshold` | `0.02..0.6` | `0.15` | Centroid travel needed to fire a swipe. | swipes fire while scrolling | swipes feel unresponsive |
| `swipe_axis_ratio` | `1..4` | `1.4` | Dominance of the main axis over the other one (1.4 = 40% margin). | diagonal movements fire as swipes | near-horizontal swipes miss |
| `swipe_arm_window_ms` | `20..600` | `120` | All swipe fingers must land within this window from the first contact, otherwise the sequence cannot become a swipe. | your fingers land slowly | a stray contact during a scroll becomes a swipe |

Notes on the algorithm:

- A **tap** is a contact that lifts with duration ≤ `tap_max_ms` and maximum travel
  ≤ `tap_max_travel`.
- A **double tap** requires two finalized tap groups with the same finger count,
  the first ending before the second starts, and the gap ≤ `double_tap_gap_ms`.
- A **triple tap** continues that chain with a third group of the same finger
  count inside the same gap, and emits `triple_tap_<fingers>`. Only finger counts
  with a bound `triple_tap_<fingers>` are chained: for those the `double_tap` fires
  when the gap expires without a third tap (the reader ticks the engine every
  50 ms while the mouse is idle), while every other finger count keeps firing
  `double_tap` the moment the second tap lifts.
- A **swipe** must be armed (enough fingers down within `swipe_arm_window_ms`), keep
  at least `swipe_min_fingers` contacts down while the centroid crosses
  `swipe_threshold`, and be dominated by one axis by `swipe_axis_ratio`. It fires
  once per touch sequence.

Measured margins on real hardware: taps travel 0.003–0.004 against the 0.035
default, and with fingers down the driver never went silent for more than 203 ms,
so the defaults leave roughly ten times the margin.

## `[actions]`

Maps a gesture name to a space-separated list of Linux input-event codes in
ydotool's `code:pressed` form. An empty string means "recognised, but do nothing".

Recognised gesture names:

- `double_tap_<fingers>` — fingers `1..10`
- `triple_tap_<fingers>` — fingers `1..10`
- `swipe_<fingers>_<direction>` — fingers `1..10`, direction `left`, `right`, `up`,
  `down`

Only swipes with `fingers == swipe_min_fingers` can be produced by the engine, and
only `double_tap_1` and `double_tap_2` normally occur (double taps with 3+ fingers
are recognized if bound, and the configurator can add bindings for any finger
count). A `triple_tap_<fingers>` binding is what turns on triple-tap detection for
that finger count; leaving `triple_tap_<fingers>` unbound (or `""`) keeps double
taps instantly firing.

Defaults:

| Gesture | Keys | Result |
| --- | --- | --- |
| `double_tap_1` | `125:1 125:0` | `Super` → GNOME overview |
| `double_tap_2` | `125:1 30:1 30:0 125:0` | `Super+A` → application grid |
| `swipe_3_left` | `125:1 109:1 109:0 125:0` | `Super+Page_Down` → next workspace |
| `swipe_3_right` | `125:1 104:1 104:0 125:0` | `Super+Page_Up` → previous workspace |
| `swipe_3_up` | `""` | recognised, unbound |
| `swipe_3_down` | `""` | recognised, unbound |

Validation rules (`Config.load`):

- Action names must match
  `^(?:(?:double|triple)_tap_(?:[1-9]|10)|swipe_(?:[1-9]|10)_(?:left|right|up|down))$`.
- Each token must match `^\d+:[01]$` (`<keycode>:<1 press / 0 release>`).
- Out-of-range tuning values are rejected with a message naming the key and the
  accepted range.

### Common key codes

| Key | Code | Key | Code |
| --- | --- | --- | --- |
| `KEY_ESC` | 1 | `KEY_A` | 30 |
| `KEY_LEFTCTRL` | 29 | `KEY_D` | 32 |
| `KEY_LEFTSHIFT` | 42 | `KEY_T` | 20 |
| `KEY_LEFTALT` | 56 | `KEY_LEFT` | 105 |
| `KEY_LEFTMETA` (Super) | 125 | `KEY_RIGHT` | 106 |
| `KEY_PAGEUP` | 104 | `KEY_UP` | 103 |
| `KEY_PAGEDOWN` | 109 | `KEY_DOWN` | 108 |
| `KEY_VOLUMEUP` | 115 | `KEY_VOLUMEDOWN` | 114 |

The full table is `/usr/include/linux/input-event-codes.h`. The configurator can
capture a key combination instead of typing codes.

Examples:

```toml
[tuning]
swipe_min_fingers = 2

[actions]
swipe_2_left  = "105:1 105:0"   # KEY_LEFT  -> page back
swipe_2_right = "106:1 106:0"   # KEY_RIGHT -> page forward
double_tap_3  = "125:1 32:1 32:0 125:0"   # Super+D, three-finger double tap
double_tap_2  = ""              # recognised, does nothing
triple_tap_1  = "125:1 20:1 20:0 125:0"   # Super+T, one-finger triple tap
```

Then `systemctl --user restart mmgest.service`. Verify with
`mmgest --debug --dry-run`, which prints every recognised gesture and the dispatch
it would perform.

## Scroll feel (kernel module parameters)

Scroll speed and acceleration are driver parameters, not part of the daemon. The
installer writes `/etc/modprobe.d/hid-magicmouse.conf` and applies the values live:

```bash
# scroll_speed: 0 (slow) .. 63 (fast), driver default 32
# scroll_acceleration: Y or N, driver default off
SCROLL_SPEED=45 SCROLL_ACCELERATION=Y ./install.sh
```

Manual/live change without reinstalling:

```bash
echo 45 | sudo tee /sys/module/hid_magicmouse/parameters/scroll_speed
echo Y  | sudo tee /sys/module/hid_magicmouse/parameters/scroll_acceleration
```

## Device identity override examples

Pin the Magic Mouse 1st gen:

```toml
[device]
vendor = 0x05ac
product = 0x030d
```

Pin the Bluetooth Magic Mouse 2:

```toml
[device]
vendor = 0x004c
product = 0x0269
```

Remove both keys (or comment them) to accept every supported Magic Mouse again.
