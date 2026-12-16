---
name: Bug report
about: Report a problem with mmgest
title: ""
labels: bug
assignees: ""
---

**Environment**

- Magic Mouse model and ids (from `mmgest --list-devices`):
- Kernel (`uname -r`):
- Distribution and desktop (`echo $XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP`):
- Installed from (commit/tag):

**What happened**

<!-- What you did, what you expected, what occurred instead. -->

**Logs and diagnostics**

```
mmgest --list-devices
systemctl --user status mmgest.service ydotool.service --no-pager
journalctl --user -u mmgest.service -n 60 --no-pager
```

**Config**

```toml
# Relevant sections of ~/.config/magic-mouse-gestures/config.toml (redact personal data)
```
