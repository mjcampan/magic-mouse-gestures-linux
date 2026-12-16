#!/usr/bin/env bash
# Install the Magic Mouse gesture daemon.
#
# Run as your own user, never with sudo: the script asks for sudo only for the
# steps that need root, and the only privileged change it makes by default is a
# udev rule that grants the session user an ACL on Apple Magic Mice and on
# /dev/uinput. It never adds you to a group unless you explicitly say yes.
#
# Idempotent: running it again leaves the machine in the same state.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
user="$(id -un)"
scroll_speed="${SCROLL_SPEED:-45}"
scroll_acceleration="${SCROLL_ACCELERATION:-Y}"
udev_rule=/etc/udev/rules.d/60-magic-mouse-gestures.rules
modprobe_conf=/etc/modprobe.d/hid-magicmouse.conf
modprobe_backup=${modprobe_conf}.mmgest-backup
bin_dir="$HOME/.local/bin"
bin_link="$bin_dir/mmgest"
config_bin_link="$bin_dir/mmgest-config"
applications_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons_dir="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
desktop_entry="$applications_dir/org.mmgest.MmgestConfig.desktop"
icon_file="$icons_dir/org.mmgest.MmgestConfig.svg"
# Keep this in sync with mmgest.cli: the daemon resolves
# $XDG_CONFIG_HOME/magic-mouse-gestures/config.toml (default ~/.config).
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/magic-mouse-gestures"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
state_file="$config_dir/install-state"

say() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
ok() { printf '\033[1;32m  ok\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m  !\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m  x\033[0m %s\n' "$*" >&2; exit 1; }

state_get() {
    [ -f "$state_file" ] || return 0
    sed -n "s/^$1=//p" "$state_file" | tail -1
}

state_set() {
    mkdir -p "$config_dir"
    local tmp="$state_file.tmp"
    if [ -f "$state_file" ]; then
        grep -v "^$1=" "$state_file" > "$tmp" || true
    else
        : > "$tmp"
    fi
    printf '%s=%s\n' "$1" "$2" >> "$tmp"
    mv "$tmp" "$state_file"
}

# ---- preflight: validate everything before touching the system --------------
[ "$(id -u)" -ne 0 ] || fail "run this as your own user, not with sudo"
case "$scroll_speed" in
'' | *[!0-9]*) fail "SCROLL_SPEED must be an integer between 0 and 63" ;;
esac
[ "$scroll_speed" -le 63 ] || fail "SCROLL_SPEED must be between 0 and 63 (got $scroll_speed)"
case "$scroll_acceleration" in
Y | N) ;;
*) fail "SCROLL_ACCELERATION must be Y or N (got $scroll_acceleration)" ;;
esac

say "1/7 Packages (ydotool, python3-evdev, acl, GTK4/libadwaita)"
install_packages() {
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update -qq || true
        sudo apt-get install -y ydotool python3-evdev acl \
            python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y ydotool python3-evdev acl \
            python3-gobject gtk4 libadwaita
    elif command -v pacman >/dev/null 2>&1; then
        sudo pacman -S --needed --noconfirm ydotool python-evdev acl \
            python-gobject gtk4 libadwaita
    elif command -v zypper >/dev/null 2>&1; then
        sudo zypper --non-interactive install ydotool python3-evdev acl \
            python3-gobject typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 libadwaita-1-0
    else
        warn "no supported package manager found (apt-get, dnf, pacman, zypper)"
        warn "install manually: ydotool, python3-evdev (python-evdev), acl, GTK4, libadwaita, PyGObject"
        return 0
    fi
}
if install_packages; then
    ok "dependencies installed (or already present)"
else
    warn "some packages could not be installed; install them manually (see README)"
fi

say "2/7 udev rules: read the Magic Mouse, write /dev/uinput"
rule_existed="$(state_get created_udev_rule)"
if cmp -s "$repo/config/60-magic-mouse-gestures.rules" "$udev_rule" 2>/dev/null; then
    ok "rules unchanged"
else
    sudo install -D -m 0644 "$repo/config/60-magic-mouse-gestures.rules" "$udev_rule"
    ok "rules installed at $udev_rule"
fi
[ "$rule_existed" = 1 ] || state_set created_udev_rule 1
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=input --action=change
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput --action=change

say "3/7 /dev/uinput access for ydotoold (no group change)"
uinput_ready=0
for _ in 1 2 3 4 5; do
    if [ -w /dev/uinput ]; then
        uinput_ready=1
        break
    fi
    sleep 1
done
if [ "$uinput_ready" = 1 ]; then
    ok "the udev rule granted your session an ACL on /dev/uinput"
else
    if sudo setfacl -m "u:$user:rw" /dev/uinput 2>/dev/null && [ -w /dev/uinput ]; then
        uinput_ready=1
        state_set used_acl_bridge 1
        warn "the udev ACL did not reach /dev/uinput; applied a session-scoped ACL instead"
        warn "after a reboot that ACL is gone - run ./install.sh again (or reboot with the rule active)"
    fi
fi
if [ "$uinput_ready" != 1 ] && [ -t 0 ]; then
    warn "without /dev/uinput ydotoold cannot press keys."
    warn "the last resort is adding $user to group input, which grants read access"
    warn "to EVERY input device on this machine, including your keyboard."
    read -r -p "Add $user to group input? [y/N] " answer
    case "$answer" in
    [yY]*)
        sudo usermod -aG input "$user"
        state_set added_group_input 1
        warn "added to group input; effective on your next login"
        ;;
    *) warn "skipped; gestures will be recognised but no keys will be pressed" ;;
    esac
fi
[ "$uinput_ready" = 1 ] || state_set added_group_input "$(state_get added_group_input)"

say "4/7 Scroll parameters for hid_magicmouse"
desired="$(mktemp)"
trap 'rm -f "$desired"' EXIT
{
    echo "# Magic Mouse scroll feel - managed by magic-mouse-gestures"
    echo "# scroll_speed: 0 (slow) .. 63 (fast); scroll_acceleration: Y or N"
    echo "options hid_magicmouse scroll_speed=$scroll_speed scroll_acceleration=$scroll_acceleration"
} > "$desired"
owned_conf="$(state_get created_modprobe_conf)"
if [ -f "$modprobe_conf" ] && [ "$owned_conf" != 1 ] && ! cmp -s "$desired" "$modprobe_conf"; then
    if [ ! -f "$modprobe_backup" ]; then
        sudo cp -p "$modprobe_conf" "$modprobe_backup"
        ok "existing $modprobe_conf backed up to $modprobe_backup"
    fi
fi
sudo install -D -m 0644 "$desired" "$modprobe_conf"
state_set created_modprobe_conf 1
ok "persistent settings in $modprobe_conf"
params=/sys/module/hid_magicmouse/parameters
if [ -d "$params" ]; then
    printf '%s' "$scroll_speed" | sudo tee "$params/scroll_speed" >/dev/null
    printf '%s' "$scroll_acceleration" | sudo tee "$params/scroll_acceleration" >/dev/null
    live_speed="$(cat "$params/scroll_speed" 2>/dev/null || echo '?')"
    live_accel="$(cat "$params/scroll_acceleration" 2>/dev/null || echo '?')"
    if [ "$live_speed" = "$scroll_speed" ] && [ "$live_accel" = "$scroll_acceleration" ]; then
        ok "applied live: scroll_speed=$live_speed scroll_acceleration=$live_accel"
    else
        warn "could not confirm the live values (read back scroll_speed=$live_speed scroll_acceleration=$live_accel)"
    fi
else
    warn "hid_magicmouse is not loaded; values apply when the mouse connects"
fi

say "5/7 Launchers, configuration and desktop entry"
mkdir -p "$bin_dir" "$config_dir" "$unit_dir" "$applications_dir" "$icons_dir"
chmod +x "$repo/bin/mmgest" "$repo/bin/mmgest-config"
ln -sfn "$repo/bin/mmgest" "$bin_link"
ln -sfn "$repo/bin/mmgest-config" "$config_bin_link"
ok "launchers: $bin_link and $config_bin_link"
# Exec must be absolute: a desktop entry does not inherit the shell PATH.
sed "s|^Exec=.*|Exec=$config_bin_link|" \
    "$repo/data/org.mmgest.MmgestConfig.desktop" > "$desktop_entry"
install -m 0644 "$repo/data/org.mmgest.MmgestConfig.svg" "$icon_file"
state_set created_desktop_entry 1
state_set created_icon 1
command -v update-desktop-database >/dev/null 2>&1 && \
    update-desktop-database "$applications_dir" >/dev/null 2>&1 || true
command -v gtk4-update-icon-cache >/dev/null 2>&1 && \
    gtk4-update-icon-cache -q -t -f "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" 2>/dev/null || true
ok "desktop entry and icon installed (GNOME application grid: Magic Mouse)"
if [ -f "$config_dir/config.toml" ]; then
    ok "existing configuration kept: $config_dir/config.toml"
else
    install -m 0644 "$repo/config/config.toml" "$config_dir/config.toml"
    ok "configuration created: $config_dir/config.toml"
fi

say "6/7 User services"
ydotool_was_enabled=0
systemctl --user is-enabled ydotool.service >/dev/null 2>&1 && ydotool_was_enabled=1
[ "$ydotool_was_enabled" = 1 ] || state_set enabled_ydotool 1
sed "s|^Documentation=.*|Documentation=file:$repo/README.md|" \
    "$repo/systemd/mmgest.service" > "$unit_dir/mmgest.service"
systemctl --user daemon-reload
if systemctl --user enable --now ydotool.service; then
    ok "ydotool.service: $(systemctl --user is-active ydotool.service)"
else
    warn "ydotool.service could not be started (journalctl --user -u ydotool)"
fi
if systemctl --user enable mmgest.service >/dev/null; then
    systemctl --user restart mmgest.service \
        || warn "mmgest.service failed to start (journalctl --user -u mmgest)"
else
    warn "could not enable mmgest.service"
fi
sleep 2

say "7/7 Verification"
status=0
for svc in ydotool.service mmgest.service; do
    state="$(systemctl --user is-active "$svc" || true)"
    if [ "$state" = active ]; then
        ok "$svc: active"
    else
        warn "$svc: ${state:-unknown} (journalctl --user -u ${svc%.service})"
        status=1
    fi
done
if "$bin_link" --list-devices 2>/dev/null | grep -qiE "vendor (05ac|004c).*multitouch=yes"; then
    ok "the Magic Mouse is readable by your user"
else
    warn "could not read the Magic Mouse; check it is connected and the udev rule is active"
fi

cat <<EOF

Done. Try these gestures on the mouse surface:
  · double tap, 1 finger        -> overview
  · double tap, 2 fingers       -> applications
  · 3-finger swipe left/right   -> next/previous workspace

Troubleshooting:
  mmgest-config                    # configuración gráfica (también en la grilla de apps)
  systemctl --user status mmgest
  journalctl --user -u mmgest -f
  $bin_link --debug --dry-run      # show events and gestures without pressing keys
  ./uninstall.sh                    # undo everything this script changed
EOF

if [ "$(state_get used_acl_bridge)" = 1 ]; then
    warn "a session-scoped ACL was used; re-run ./install.sh after your next reboot"
fi
exit "$status"
