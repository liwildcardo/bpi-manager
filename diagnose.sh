#!/bin/ash
echo "=== ip route show ==="
ip route show
echo "=== ip rule ==="
ip rule
echo "=== ping default (no bind) ==="
ping -c2 -W2 192.168.1.1
echo "=== ping -I phy1-sta0 ==="
ping -c2 -W2 -I phy1-sta0 192.168.1.1
echo "=== ping -I 192.168.1.10 (source ip) ==="
ping -c2 -W2 -I 192.168.1.10 192.168.1.1
echo "=== ip route get from vif source ==="
ip route get 192.168.1.1 from 192.168.1.10 2>&1
echo "=== ubus network.interface methods ==="
ubus -v list network.interface 2>&1 | head -40
echo "=== per-iface object? ==="
ubus list 2>/dev/null | grep -E 'network.interface' | head -10
echo "=== hwsim ==="
modinfo mac80211_hwsim 2>&1 | head -3
ls /lib/modules/*/mac80211_hwsim* 2>/dev/null
echo "=== wifi status (sta line) ==="
wifi status 2>/dev/null | grep -E '"ssid"|"bssid"|"channel"|"up"|sta' | head -20
