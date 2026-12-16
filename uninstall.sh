#!/usr/bin/env bash
# Remove the Magic Mouse gesture daemon. Run as your own user, not with sudo.
#
# Idempotent inverse of install.sh: it only undoes what install.sh recorded in
# install-state, restores a modprobe backup when there is one, and never
# removes a group membership behind your back (it tells you the command).
#
# Pass --purge to also delete your local configuration.
set -euo pipefail

user="$(id -un)"
udev_rule=/etc/udev/rules.d/60-magic-mouse-gestures.rules
modprobe_conf=/etc/modprobe.d/hid-magicmouse.conf
modprobe_backup=${modprobe_conf}.mmgest-backup
bin_link="$HOME/.local/bin/mmgest"
config_bin_link="$HOME/.local/bin/mmgest-config"
applications_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
desktop_entry="$applications_dir/org.mmgest.MmgestConfig.desktop"
icon_file="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps/org.mmgest.MmgestConfig.svg"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/magic-mouse-gestures"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
state_file="$config_dir/install-state"
purge=no

[ "${1:-}" = "--purge" ] && purge=yes

say() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
ok() { printf '\033[1;32m  ok\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m  !\033[0m %s\n' "$*"; }

state_get() {
    [ -f "$state_file" ] || return 0
    sed -n "s/^$1=//p" "$state_file" | tail -1
}

[ "$(id -u)" -ne 0 ] || {
    printf 'Run this as your own user, not with sudo.\n' >&2
    exit 1
}

say "1/5 User services"
systemctl --user disable --now mmgest.service 2>/dev/null || true
rm -f "$unit_dir/mmgest.service"
systemctl --user daemon-reload
ok "mmgest.service disabled and removed"
if [ "$(state_get enabled_ydotool)" = 1 ]; then
    systemctl --user disable --now ydotool.service 2>/dev/null || true
    ok "ydotool.service disabled (this project enabled it)"
else
    ok "left ydotool.service alone (it was already enabled or not ours)"
fi

say "2/5 Launchers, desktop entry and configuration"
rm -f "$bin_link" "$config_bin_link"
if [ "$(state_get created_desktop_entry)" = 1 ] || [ -f "$desktop_entry" ]; then
    rm -f "$desktop_entry"
    command -v update-desktop-database >/dev/null 2>&1 && \
        update-desktop-database "$applications_dir" >/dev/null 2>&1 || true
    ok "desktop entry removed"
fi
if [ "$(state_get created_icon)" = 1 ] || [ -f "$icon_file" ]; then
    rm -f "$icon_file"
    ok "icon removed"
fi
ok "launchers removed"

say "3/5 System rules"
if [ -f "$udev_rule" ] && [ "$(state_get created_udev_rule)" = 1 ]; then
    sudo rm -f "$udev_rule"
    sudo udevadm control --reload-rules
    # Retrigger so the ACL granted by the removed rule is actually dropped.
    sudo udevadm trigger --subsystem-match=input --action=change
    sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput --action=change
    ok "udev rule removed and ACLs re-evaluated"
elif [ -f "$udev_rule" ]; then
    warn "$udev_rule exists but was not created by this installer; leaving it in place"
else
    ok "udev rule already absent"
fi
if [ "$(state_get created_modprobe_conf)" = 1 ]; then
    if [ -f "$modprobe_backup" ]; then
        sudo mv -f "$modprobe_backup" "$modprobe_conf"
        ok "restored the previous $modprobe_conf"
    else
        sudo rm -f "$modprobe_conf"
        ok "module configuration removed (current scroll setting lasts until reboot)"
    fi
else
    ok "left $modprobe_conf alone (not created by this installer)"
fi

say "4/5 Session access"
sudo setfacl -x "u:$user" /dev/uinput 2>/dev/null || true
ok "session ACL on /dev/uinput removed (if any)"
if [ "$(state_get added_group_input)" = 1 ] || id -nG "$user" | tr ' ' '\n' | grep -qx input; then
    warn "group input grants read access to every input device; this installer never added"
    warn "you to it without asking, so remove it manually if you no longer want it:"
    printf '      sudo gpasswd -d %s input\n' "$user"
fi

say "5/5 Local configuration"
rm -f "$state_file"
if [ "$purge" = yes ]; then
    rm -rf "$config_dir"
    ok "configuration removed ($config_dir)"
else
    ok "configuration kept in $config_dir (use --purge to delete it)"
fi
