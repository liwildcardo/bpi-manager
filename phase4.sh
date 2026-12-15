#!/bin/ash
echo "=== vif0 now ==="
ifstatus vif0_net | grep -E '"up"|"address"'
logread | grep vif0_net | grep -vE 'DSCP|MLD' | tail -4
echo "=== wpa sockets (was phy0-sta0 re-added after bounce?) ==="
ls -la /var/run/wpa_supplicant/
echo "=== phy0-sta0 link state ==="
ip link show phy0-sta0 | head -2
echo "=== wifi reload to re-push STA iface to wpa ==="
wifi reload
sleep 8
ls -la /var/run/wpa_supplicant/
logread | grep -E 'phy0-sta0' | grep -vE 'DSCP|MLD|PMKSA' | tail -10
echo "=== wait up to 60s for association ==="
i=0
while [ $i -lt 20 ]; do
  a=$(iwinfo phy0-sta0 assoclist 2>/dev/null | head -1)
  if [ -n "$a" ]; then echo "ASSOC_OK: $a"; break; fi
  i=$((i+1)); sleep 3
done
ifstatus vif1_net | grep -E '"up"|"address"'
