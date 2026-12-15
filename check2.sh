#!/bin/ash
echo "=== vif0 after radio bounce ==="
ifstatus vif0_net | grep -E '"up"|"address"|"route"' | head -6
logread | grep 'vif0_net' | grep -vE 'DSCP|MLD' | tail -8
echo "=== is own AP visible from STA scan? ==="
iw dev phy0-sta0 scan 2>/dev/null | grep -E '^BSS|SSID:' | grep -B1 'SSID: ImmortalWrt'
echo "--- own bssid exact ---"
iw dev phy0-sta0 scan 2>/dev/null | grep -c '4a:66:d7:ca:28:2d'
echo "=== all BSS on phy0-sta0 scan (bssid|ssid) ==="
iw dev phy0-sta0 scan 2>/dev/null | awk '/^BSS /{b=$2} /SSID:/{print b, substr($0,8)}' | head -20
