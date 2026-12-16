"""Command line entry point for the Magic Mouse gesture daemon."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from . import __version__
from .config import Config
from .dispatch import Dispatcher
from .gestures import Gesture, GestureEngine

def _default_config() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "magic-mouse-gestures" / "config.toml"


DEFAULT_CONFIG = _default_config()

EXIT_NO_DEVICE = 3
EXIT_DEVICE_LOST = 4

# A Magic Mouse drops its Bluetooth link when it idles. Wait for it in-process
# instead of exiting and losing ten seconds on every sleep/wake cycle.
RECONNECT_INTERVAL_S = 2.0
RECONNECT_LOG_EVERY = 15


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mmgest",
        description="macOS-style gestures for the Apple Magic Mouse on GNOME/Wayland.",
    )
    parser.add_argument("-c", "--config", type=Path, default=None,
                        help="config file (default: $XDG_CONFIG_HOME/magic-mouse-gestures/config.toml)")
    parser.add_argument("-d", "--dry-run", action="store_true",
                        help="recognise gestures and log them without pressing keys")
    parser.add_argument("-v", "--debug", action="store_true",
                        help="log every touch event and gesture threshold decision")
    parser.add_argument("--list-devices", action="store_true",
                        help="list input devices and exit")
    parser.add_argument("--version", action="version", version=f"mmgest {__version__}")
    return parser


def _stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _require_evdev() -> bool:
    try:
        import evdev  # noqa: F401
    except ImportError:
        _stderr("mmgest: python3-evdev is missing; run ./install.sh")
        return False
    return True


def _list_devices() -> int:
    import evdev

    from .reader import has_multitouch

    for path in evdev.list_devices():
        try:
            device = evdev.InputDevice(path)
        except OSError as exc:
            _stderr(f"{path}: unreadable ({exc})")
            continue
        info = device.info
        print(
            f"{path}\t{device.name}\tvendor {info.vendor:04x}\t"
            f"product {info.product:04x}\t"
            f"multitouch={'yes' if has_multitouch(device) else 'no'}"
        )
        device.close()
    return 0


def _wait_for_device(config: Config, log) -> "object":
    from .reader import DeviceNotFound, find_device

    attempt = 0
    while True:
        time.sleep(RECONNECT_INTERVAL_S)
        attempt += 1
        try:
            device = find_device(config)
        except DeviceNotFound:
            if attempt % RECONNECT_LOG_EVERY == 0:
                _stderr(f"mmgest: still waiting for the mouse ({attempt} attempts)")
            continue
        _stderr(f"mmgest: mouse reconnected after {attempt} attempt(s)")
        return device


def run(args: argparse.Namespace) -> int:
    from .reader import DeviceNotFound, TouchReader, find_device

    default_config = _default_config()
    config_path = args.config if args.config is not None else (
        default_config if default_config.exists() else None
    )
    try:
        config = Config.load(config_path)
    except (ValueError, OSError) as exc:
        _stderr(f"mmgest: invalid config: {exc}")
        return 2

    log = _stderr if args.debug else (lambda _m: None)
    engine = GestureEngine(config.tuning, triple_taps=config.triple_tap_counts)
    dispatcher = Dispatcher(
        config.actions,
        key_delay_ms=config.key_delay_ms,
        dry_run=args.dry_run,
        log=_stderr,
    )

    def on_gesture(gesture: Gesture) -> None:
        dispatcher.fire(gesture.kind)

    try:
        device = find_device(config)
    except DeviceNotFound as exc:
        _stderr(f"mmgest: {exc}")
        return EXIT_NO_DEVICE

    try:
        while True:
            reader = TouchReader(device, engine, log=log, notify=_stderr)
            try:
                reader.run(on_gesture)
                return 0
            except OSError as exc:
                _stderr(f"mmgest: device lost ({exc}); waiting for the mouse to come back")
            finally:
                device.close()
            engine.reset()
            device = _wait_for_device(config, log)
    except KeyboardInterrupt:
        return 0
    finally:
        device.close()


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if not _require_evdev():
        return 2
    if args.list_devices:
        return _list_devices()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
