#!/bin/ash
# Phase 1: create test VIF-0 on radio1 -> real DUT (TP-Link_92C0 /5G C2)
# Mirrors the tool's _configure_vif section naming so tool cleanup can find it.
set -x
uci set wireless.vif_0=wifi-iface
uci set wireless.vif_0.device='radio1'
uci set wireless.vif_0.mode='sta'
uci set wireless.vif_0.network='vif0_net'
uci set wireless.vif_0.ssid='TP-Link_92C0'
uci set wireless.vif_0.bssid='8C:86:DD:48:92:C2'
uci set wireless.vif_0.encryption='sae-mixed'
uci set wireless.vif_0.key='G5vr4azkM7'
uci set wireless.vif_0.macaddr='02:11:22:33:44:55'
uci set wireless.vif_0.disabled='0'
uci set network.vif0_net=interface
uci set network.vif0_net.proto='dhcp'
uci set firewall.vif0_zone_cfg=zone
uci set firewall.vif0_zone_cfg.name='vif0'
uci set firewall.vif0_zone_cfg.network='vif0_net'
uci set firewall.vif0_zone_cfg.input='REJECT'
uci set firewall.vif0_zone_cfg.output='ACCEPT'
uci set firewall.vif0_zone_cfg.forward='REJECT'
uci set firewall.vif0_zone_fwd=forwarding
uci set firewall.vif0_zone_fwd.src='vif0'
uci set firewall.vif0_zone_fwd.dest='wan'
uci commit wireless
uci commit network
uci commit firewall
/etc/init.d/network reload
wifi reload
/etc/init.d/firewall reload
echo "=== config applied, waiting for association/DHCP ==="
i=0
while [ $i -lt 60 ]; do
  s=$(ifstatus vif0_net 2>/dev/null)
  ip=$(echo "$s" | grep '"address"' | head -1)
  up=$(echo "$s" | grep '"up": true')
  if [ -n "$ip" ]; then
    echo "GOT_IP after ${i}x2s: $ip"
    break
  fi
  i=$((i+1))
  sleep 2
done
echo "=== final ifstatus ==="
ifstatus vif0_net
echo "=== assoclist ==="
iwinfo phy1-sta0 assoclist 2>/dev/null | head -5
echo "=== recent log ==="
logread | grep -E 'vif0_net|phy1-sta0' | grep -vE 'DSCP|MLD|PMKSA|DPP' | tail -25
