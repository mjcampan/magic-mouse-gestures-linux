"""Pure configuration layer for any frontend (GTK app today, TUI tomorrow).

Nothing here imports a GUI toolkit and nothing here runs a subprocess: the module
only knows how to describe every knob, translate a key combination into ydotool's
key-code form, detect two gestures fighting over the same combination, and write
the configuration file with a backup and through the daemon's own validation.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import (
    DEFAULT_ACTIONS,
    KEY_DELAY_RANGE,
    TUNING_RANGES,
    Config,
    Tuning,
)
from .i18n import T, tf

# --- input-event codes -------------------------------------------------------

MODIFIER_CODES: dict[str, int] = {
    "ctrl": 29,
    "shift": 42,
    "alt": 56,
    "super": 125,
}
MODIFIER_ORDER: tuple[str, ...] = ("ctrl", "shift", "alt", "super")

KEY_CODES: dict[str, int] = {
    # letters
    **{letter: code for letter, code in zip(
        "abcdefghijklmnopqrstuvwxyz",
        (30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50,
         49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44),
    )},
    # digits (top row)
    **{digit: code for digit, code in zip("1234567890", range(2, 12))},
    # function keys
    **{f"f{n}": code for n, code in zip(range(1, 11), range(59, 69))},
    "f11": 87,
    "f12": 88,
    # navigation and editing
    "escape": 1, "tab": 15, "backspace": 14, "enter": 28, "space": 57,
    "insert": 110, "delete": 111, "home": 102, "end": 107,
    "pageup": 104, "pagedown": 109,
    "left": 105, "right": 106, "up": 103, "down": 108,
    "print": 99, "menu": 139,
    # punctuation (US layout names as GDK reports them)
    "minus": 12, "equal": 13, "bracketleft": 26, "bracketright": 27,
    "semicolon": 39, "apostrophe": 40, "grave": 41, "backslash": 43,
    "comma": 51, "period": 52, "slash": 53,
}

CODE_NAMES: dict[int, str] = {code: name for name, code in KEY_CODES.items()}
CODE_NAMES.update({code: name for name, code in MODIFIER_CODES.items()})

PRETTY_NAMES: dict[str, str] = {
    "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "super": "Super",
    "escape": "Esc", "pageup": "PageUp", "pagedown": "PageDown",
    "enter": "Enter", "tab": "Tab", "space": "Space", "backspace": "Backspace",
    "delete": "Del", "insert": "Ins", "print": "Print",
}


def pretty(name: str) -> str:
    return PRETTY_NAMES.get(name, name.upper() if len(name) == 1 else name.capitalize())


# --- key combinations -------------------------------------------------------


def to_key_spec(modifiers: list[str] | tuple[str, ...], key: str | None) -> str:
    """Build a ydotool key specification: press modifiers, tap key, release.

    ``key=None`` taps the modifiers alone (Super on its own opens the overview):

    >>> to_key_spec(["ctrl", "alt"], "h")
    '29:1 56:1 35:1 35:0 56:0 29:0'
    >>> to_key_spec(["super"], None)
    '125:1 125:0'
    """
    ordered = [name for name in MODIFIER_ORDER if name in set(modifiers)]
    unknown = [name for name in modifiers if name not in MODIFIER_CODES]
    if unknown:
        raise ValueError(f"unknown modifier(s): {', '.join(unknown)}")
    pressed = [f"{MODIFIER_CODES[name]}:1" for name in ordered]
    released = [f"{MODIFIER_CODES[name]}:0" for name in reversed(ordered)]
    if key is None:
        if not ordered:
            raise ValueError("pick at least one modifier or a key")
        return " ".join([*pressed, *released])
    if key not in KEY_CODES:
        raise ValueError(f"key {key!r} has no known input-event code")
    code = KEY_CODES[key]
    return " ".join([*pressed, f"{code}:1", f"{code}:0", *released])


def combination(spec: str) -> tuple[frozenset[str], str] | None:
    """Split a spec into (modifiers, key) so two specs can be compared.

    Returns None when the spec cannot be parsed (the daemon would reject it too).
    """
    tokens = spec.split()
    if not tokens:
        return None
    pressed: list[str] = []
    tapped: str | None = None
    for index, token in enumerate(tokens):
        code_text, _, state = token.partition(":")
        if not code_text.isdigit() or state not in ("0", "1"):
            return None
        name = CODE_NAMES.get(int(code_text))
        if name is None:
            return None
        if state == "1":
            # The tapped key is the one whose release comes immediately next, which
            # also covers a bare modifier: Super alone is a valid combination.
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            if tapped is None and following == f"{code_text}:0":
                tapped = name
            else:
                pressed.append(name)
    if tapped is None:
        return None
    return frozenset(name for name in pressed if name in MODIFIER_CODES), tapped


def describe(spec: str) -> str:
    """Human-readable form, or an empty string when nothing is bound."""
    parsed = combination(spec)
    if parsed is None:
        return ""
    modifiers, key = parsed
    ordered = [pretty(name) for name in MODIFIER_ORDER if name in modifiers]
    return "+".join([*ordered, pretty(key)])


def gesture_family(name: str) -> str:
    """The gesture without its finger count: swipe_2_left -> swipe_left.

    Two gestures of the same family that press the same keys are a deliberate
    choice (the same action on two and three fingers), not a conflict.
    """
    for family in ("double_tap", "triple_tap"):
        if re.fullmatch(rf"{family}_\d+", name):
            return family
    swipe = re.fullmatch(r"swipe_\d+_(left|right|up|down)", name)
    if swipe:
        return f"swipe_{swipe.group(1)}"
    return name


# --- gesture names ----------------------------------------------------------

# Internal direction identifiers, in the order the configurator shows them. They
# are also the action-name suffixes: never translate them, or a Spanish desktop
# would write swipe_3_izquierda, which the daemon refuses to load.
DIRECTIONS: tuple[str, ...] = ("left", "right", "up", "down")

# Kind identifiers shared by the configurator dialog and the name builder.
KINDS: tuple[str, ...] = ("double", "triple", "swipe")


def gesture_name(kind: str, fingers: int, direction: str | None = None) -> str:
    """Build the action name the daemon expects for one gesture.

    >>> gesture_name("triple", 1)
    'triple_tap_1'
    >>> gesture_name("swipe", 3, "left")
    'swipe_3_left'
    """
    if kind not in KINDS:
        raise ValueError(f"unknown gesture kind: {kind!r}")
    if not 1 <= int(fingers) <= 10:
        raise ValueError(f"finger count {fingers!r} is out of 1..10")
    if kind == "swipe":
        if direction not in DIRECTIONS:
            raise ValueError(f"unknown swipe direction: {direction!r}")
        return f"swipe_{int(fingers)}_{direction}"
    return f"{kind}_tap_{int(fingers)}"


def find_conflicts(actions: dict[str, str]) -> list[str]:
    """Actions that press the same combination, compared by content not by order."""
    seen: dict[tuple[frozenset[str], str], str] = {}
    problems: list[str] = []
    for name, spec in sorted(actions.items()):
        if not spec.strip():
            continue
        parsed = combination(spec)
        if parsed is None:
            problems.append(
                tf(
                    "{title}: unreadable key combination {spec}",
                    title=gesture_title(name),
                    spec=repr(spec),
                )
            )
            continue
        previous = seen.get(parsed)
        if previous is not None and gesture_family(previous) == gesture_family(name):
            continue  # same action on a different finger count: intended
        if previous is not None:
            problems.append(
                tf(
                    "{left} and {right} both press {keys}",
                    left=gesture_title(name),
                    right=gesture_title(previous),
                    keys=describe(spec),
                )
            )
        else:
            seen[parsed] = name
    return problems


# --- knob and gesture metadata ----------------------------------------------


@dataclass(frozen=True)
class Knob:
    name: str
    title: str
    unit: str
    step: float
    raise_hint: str
    lower_hint: str
    integer: bool = False

    @property
    def minimum(self) -> float:
        return TUNING_RANGES[self.name][0]

    @property
    def maximum(self) -> float:
        return TUNING_RANGES[self.name][1]

    @property
    def default(self) -> float:
        return float(getattr(Tuning, self.name))


KNOBS: tuple[Knob, ...] = (
    Knob("tap_max_travel", "Tap travel", "fraction of the surface", 0.005,
         "taps are being dropped", "a small movement counts as a tap"),
    Knob("tap_max_ms", "Tap duration", "ms", 10,
         "slow taps are ignored", "long touches count as taps"),
    Knob("double_tap_gap_ms", "Double-tap gap", "ms", 25,
         "your double taps are slow", "two separate taps trigger"),
    Knob("tap_group_ms", "Tap grouping window", "ms", 10,
         "both fingers of a two-finger tap should count as one", "fingers lifting apart split a tap"),
    Knob("swipe_min_fingers", "Fingers per swipe", "fingers", 1,
         "swipes are hard to trigger", "you want swipes with fewer fingers",
         integer=True),
    Knob("swipe_threshold", "Swipe distance", "fraction of the surface", 0.01,
         "swipes fire while scrolling", "swipes feel unresponsive"),
    Knob("swipe_axis_ratio", "Swipe axis dominance", "ratio", 0.1,
         "diagonal movements fire as swipes", "near-horizontal swipes miss"),
    Knob("swipe_arm_window_ms", "Swipe start window", "ms", 10,
         "your fingers land slowly", "a stray contact during a scroll becomes a swipe"),
    Knob("contact_timeout_ms", "Stale contact timeout", "ms", 100,
         "the mouse sleeps mid-touch often", "gestures stop after a silent gap"),
)

def gesture_title(name: str) -> str:
    """Readable, translated label for a gesture name."""
    tap = re.fullmatch(r"(double|triple)_tap_(\d+)", name)
    if tap:
        fingers = int(tap.group(2))
        label = "Double tap" if tap.group(1) == "double" else "Triple tap"
        if fingers == 1:
            return T(f"{label}, 1 finger")
        return tf(f"{label}, {{n}} fingers", n=fingers)
    swipe = re.fullmatch(r"swipe_(\d+)_(left|right|up|down)", name)
    if swipe:
        fingers = int(swipe.group(1))
        direction = T(swipe.group(2))
        if fingers == 1:
            return tf("Swipe {n} finger {direction}", n=fingers, direction=direction)
        return tf("Swipe {n} fingers {direction}", n=fingers, direction=direction)
    return name


def _format(template: str, *, translate: bool = True, **values: object) -> str:
    text = T(template) if translate else template
    return text.format(**values)


def gesture_hint(name: str, *, translate: bool = True) -> str:
    """How to perform a gesture. `translate=False` keeps the generated file stable."""
    format_text = lambda template, **values: _format(  # noqa: E731
        template, translate=translate, **values
    )
    tap = re.fullmatch(r"(double|triple)_tap_(\d+)", name)
    if tap:
        fingers = int(tap.group(2))
        times = "twice" if tap.group(1) == "double" else "three times"
        if fingers == 1:
            return format_text(
                "Tap the surface " + times + " with {n} finger without dragging.",
                n=fingers,
            )
        return format_text(
            "Tap the surface " + times + " with {n} fingers without dragging.",
            n=fingers,
        )
    swipe = re.fullmatch(r"swipe_(\d+)_(left|right|up|down)", name)
    if swipe:
        fingers = int(swipe.group(1))
        direction = T(swipe.group(2)) if translate else swipe.group(2)
        return format_text(
            "Land {n} fingers together and slide them {direction}, at least the "
            "configured fraction of the surface, mostly along one axis.",
            n=fingers,
            direction=direction,
        )
    return ""


def gesture_names(actions: dict[str, str]) -> list[str]:
    """Every gesture the user has a binding for, in a stable display order."""
    def sort_key(name: str) -> tuple[int, str]:
        tap = re.fullmatch(r"(double|triple)_tap_(\d+)", name)
        if tap:
            family = 0 if tap.group(1) == "double" else 1
            return (family, f"{int(tap.group(2)):02d}")
        swipe = re.fullmatch(r"swipe_(\d+)_(left|right|up|down)", name)
        if swipe:
            order = {"left": 0, "right": 1, "up": 2, "down": 3}[swipe.group(2)]
            return (2, f"{int(swipe.group(1)):02d}{order}")
        return (3, name)

    return sorted(actions, key=sort_key)


# --- the configuration file -------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """The editable values, independent of how they were rendered."""

    actions: dict[str, str]
    tuning: dict[str, float]
    key_delay_ms: int = 12
    vendor: int | None = None
    product: int | None = None


def load_settings(path: Path | None) -> Settings:
    config = Config.load(path)
    tuning = {
        name: float(getattr(config.tuning, name)) for name in TUNING_RANGES
    }
    return Settings(
        actions=dict(config.actions),
        tuning=tuning,
        key_delay_ms=config.key_delay_ms,
        vendor=config.vendor,
        product=config.product,
    )


def load_or_defaults(path: Path | None) -> tuple[Settings, str | None]:
    """Load settings, or fall back to defaults keeping the validation error.

    The configurator must still open when the file is invalid: the user needs the
    window to read the message and to fix the file or restore a backup. Returning
    defaults keeps every page usable meanwhile.
    """
    try:
        return load_settings(path), None
    except (ValueError, OSError) as error:
        return defaults(), str(error)


def render(settings: Settings) -> str:
    """Write the whole documented file, so the comments never get lost."""
    lines: list[str] = [
        "# Magic Mouse gestures - user configuration",
        "#",
        "# Generated by mmgest-config. Every value is validated before it is",
        "# written: the daemon reads this file with the same rules, so an invalid",
        "# file can never be produced from the app.",
        "#",
        "# Keys are ydotool input-event codes in `code:pressed` form.",
        "",
        "[device]",
        "# Any Apple Magic Mouse is detected by default; uncomment both lines to",
        "# pin a single model (for example Magic Mouse 1st gen 05ac:030d, or Magic",
        "# Mouse 2 over Bluetooth 004c:0269).",
    ]
    if settings.vendor is not None:
        lines.append(f"vendor = 0x{settings.vendor:04x}")
    else:
        lines.append("# vendor = 0x05ac")
    if settings.product is not None:
        lines.append(f"product = 0x{settings.product:04x}")
    else:
        lines.append("# product = 0x030d")
    lines += [
        f"# Delay between synthetic key events, in milliseconds "
        f"({KEY_DELAY_RANGE[0]}..{KEY_DELAY_RANGE[1]}).",
        f"key_delay_ms = {settings.key_delay_ms}",
        "",
        "[tuning]",
    ]
    for knob in KNOBS:
        value = settings.tuning.get(knob.name, knob.default)
        rendered = f"{int(round(value))}" if knob.integer else f"{value:g}"
        # The generated file stays in English on purpose: changing the UI language
        # must not rewrite the user's file (and churn a backup) on the next save.
        lines.append(f"# {knob.title}: {knob.minimum:g}..{knob.maximum:g} {knob.unit}, "
                     f"default {knob.default:g}")
        lines.append(f"#   raise when: {knob.raise_hint}")
        lines.append(f"#   lower when: {knob.lower_hint}")
        lines.append(f"{knob.name} = {rendered}")
    lines += ["", "[actions]"]
    lines.append("# Recognised gesture names: double_tap_<fingers>, triple_tap_<fingers>")
    lines.append("# and swipe_<fingers>_<left|right|up|down>. An empty string means")
    lines.append("# \"recognised, but do nothing\".")
    for name in gesture_names(settings.actions):
        spec = settings.actions[name]
        hint = gesture_hint(name, translate=False)
        if hint:
            lines.append(f"# {hint}")
        readable = describe(spec) or "unbound"
        lines.append(f"{name} = {spec!r}".replace("'", '"') + f"  # {readable}")
    lines.append("")
    return "\n".join(lines)


def _backup_path(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = path.with_name(f"{path.name}.bak-{stamp}")
    counter = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.bak-{stamp}-{counter}")
        counter += 1
    return candidate


def save(path: Path, settings: Settings) -> Path | None:
    """Validate, back up, then replace atomically. Returns the backup path.

    Validation runs the daemon's own loader over the rendered text, so the app
    cannot persist anything the daemon would refuse.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = render(settings)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text)
    try:
        Config.load(temporary)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    backup = _backup_path(path) if path.exists() else None
    if backup is not None:
        shutil.copy2(path, backup)
    temporary.replace(path)
    return backup


def list_backups(path: Path) -> list[Path]:
    path = Path(path)
    return sorted(path.parent.glob(f"{path.name}.bak-*"), reverse=True)


def restore(path: Path, backup: Path) -> Path | None:
    """Put a backup back in place, keeping a backup of what was replaced."""
    path, backup = Path(path), Path(backup)
    if not backup.exists():
        raise FileNotFoundError(backup)
    Config.load(backup)  # refuse to restore something the daemon would reject
    previous = _backup_path(path) if path.exists() else None
    if previous is not None:
        shutil.copy2(path, previous)
    shutil.copy2(backup, path)
    return previous


def defaults() -> Settings:
    """A settings object holding every built-in default."""
    return Settings(
        actions=dict(DEFAULT_ACTIONS),
        tuning={name: float(getattr(Tuning, name)) for name in TUNING_RANGES},
        key_delay_ms=12,
    )
