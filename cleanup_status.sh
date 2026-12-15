#!/bin/ash
echo "===== remove dead vif_1 (self-association impossible) ====="
uci delete wireless.vif_1 2>/dev/null
uci delete network.vif1_net 2>/dev/null
uci delete firewall.vif1_zone_cfg 2>/dev/null
uci delete firewall.vif1_zone_fwd 2>/dev/null
uci commit wireless
uci commit network
uci commit firewall
wifi reload
sleep 3
echo "===== monitor: any SPONTANEOUS disconnects? ====="
grep -E 'DISCONNECTED|deauthenticating|link connectivity loss' /root/vif_monitor.log | grep -v locally_generated | tail -10
echo "(above: AP-initiated events only; empty = none)"
echo "===== monitor: renew events ====="
grep -E 'sending renew|lease of' /root/vif_monitor.log | tail -5
echo "===== monitor: last 6 samples ====="
grep '^12-08' /root/vif_monitor.log | tail -6
echo "===== current state ====="
ifstatus vif0_net | grep -E '"up"|"address"|"lease"' | head -4
ip rule show
echo "===== vif0 uptime (assoc stability) ====="
iw dev phy1-sta0 station dump 2>/dev/null | grep 'connected time'
logread | grep -c 'CTRL-EVENT-CONNECTED'
