#!/bin/ash
echo "=== monitor alive? ==="
ps | grep -E 'ash /tmp/mon|mon.sh' | grep -v grep
tail -5 /root/vif_monitor.log 2>/dev/null
echo "=== dmesg phy0-sta0 ==="
dmesg | grep -E 'phy0-sta0' | tail -10
echo "=== trigger scan on phy0-sta0 ==="
iw dev phy0-sta0 scan trigger 2>&1
sleep 3
iw dev phy0-sta0 scan dump 2>/dev/null | grep -E 'BSS |SSID:' | head -8
echo "=== wpa global list ==="
ls -la /var/run/wpa_supplicant/
echo "=== bounce STA iface ==="
ip link set phy0-sta0 down 2>&1
sleep 1
ip link set phy0-sta0 up 2>&1
sleep 6
logread | grep 'phy0-sta0' | grep -vE 'DSCP|MLD' | tail -10
iwinfo phy0-sta0 assoclist 2>/dev/null | head -3
ifstatus vif1_net | grep -E '"up"|"address"'
