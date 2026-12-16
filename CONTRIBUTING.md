# Contributing to mmgest

Thanks for helping make Magic Mouse gestures work on Linux. This document covers
the development setup, the code map, the conventions and how to propose changes.

## Ground rules

- Be respectful and constructive; this project is MIT-licensed and welcomes
  issues and pull requests from anyone.
- Tested platform today: Ubuntu (26.04) + GNOME/Wayland with Magic Mouse 2
  (`004c:0269`) and Magic Mouse 1st gen (`05ac:030d`). Reports from other
  distributions, kernels or compositors are very welcome.
- Do not commit personal paths, credentials, or model-specific hardcodes.
- English is used for code, comments, commit messages and documentation.

## Development setup

Requirements: Python 3.11+ and `python3-evdev` (for the reader/device tests):

```bash
git clone https://github.com/mjcampan/magic-mouse-gestures-linux.git
cd mmgest
sudo apt-get install python3-evdev       # Debian/Ubuntu; python-evdev on Arch
python3 -m unittest discover -s tests -v
```

No hardware, display or root is needed to run the test suite: the gesture engine,
configuration layer, device matching (mocked `evdev`) and dispatch are isolated and
tested with fakes. To exercise the real system, run `./install.sh` on a session
with a Magic Mouse.

Useful local checks:

```bash
python3 -m unittest discover -s tests -v
bash -n install.sh uninstall.sh
python3 -m compileall -q src
```

## Code map

| File | Role |
| --- | --- |
| `src/mmgest/gestures.py` | Pure gesture recognizer (`GestureEngine`, `Tuning`). Never imports I/O. |
| `src/mmgest/config.py` | Config dataclass, validation, ranges, device matching. |
| `src/mmgest/reader.py` | evdev device discovery and protocol-B decoding. |
| `src/mmgest/dispatch.py` | `ydotool` invocation, dry-run, error reporting. |
| `src/mmgest/cli.py` | Daemon command line, main loop, reconnect loop. |
| `src/mmgest/service.py` | systemd/journal helpers used by the configurator. |
| `src/mmgest/settings.py` | Pure settings layer: knobs, key combos, conflicts, save/restore. |
| `src/mmgest/i18n.py` | English source strings and Spanish catalog. |
| `src/mmgest/app.py` | GTK4/libadwaita configurator. |
| `docs/architecture.md` | Design, data flow, security model. |
| `docs/configuration.md` | Every config key, range and example. |
| `docs/troubleshooting.md` | Diagnostic flow. |

## Conventions

- **Test-first** for behaviour changes: add or update a test that fails first,
  then implement until the suite is green. Tests use `unittest` and the `#[Test]`
  equivalents are plain `test_*` methods; no pytest required.
- Keep `gestures.py`, `config.py` and `settings.py` free of I/O and GUI imports so
  they stay testable without a session.
- **Backward compatibility**: existing `config.toml` files must keep loading with
  the same semantics (including explicit `vendor`/`product` pins). Config format
  changes need a migration note in the PR.
- Every new user-visible string in the configurator needs an English source
  string plus a Spanish entry in `i18n.py` (a test enforces the catalog).
- Commit messages follow Conventional Commits (`fix:`, `feat:`, `docs:`, `test:`,
  `refactor:`, `chore:`), with a concise body explaining the why.
- Do not weaken the udev rule or the installer's security fallback ladder: access
  stays scoped to Magic Mouse product ids and `/dev/uinput`; group `input` is only
  offered after an explicit interactive prompt.

## Pull requests

1. Fork the repo and branch from `main`.
2. Keep the change focused; include tests and documentation with behaviour
   changes.
3. Run the full suite and `bash -n install.sh uninstall.sh`, and paste the results
   in the PR description.
4. Describe what you tested on real hardware (model, ids, kernel, desktop) — or
   say explicitly that it is CI/unit-tested only.
5. One logical change per PR; separate refactors from behaviour changes.

## Reporting bugs

Use the issue template and include:

- Magic Mouse model and its `vendor:product` ids (`mmgest --list-devices`)
- kernel version (`uname -r`), distribution, desktop and session type
  (`echo $XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP`)
- `systemctl --user status mmgest.service ydotool.service --no-pager`
- the last lines of `journalctl --user -u mmgest.service -n 60 --no-pager`
- the relevant sections of `~/.config/magic-mouse-gestures/config.toml`
  (redact anything personal)

## License

By contributing you agree that your contributions are licensed under the MIT
License (see [LICENSE](LICENSE)).
