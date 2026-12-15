#!/bin/ash
echo "=== current channels ==="
iwinfo phy0-ap0 info | sed -n '2,4p'
iwinfo phy1-ap0 info | sed -n '2,4p'
echo "=== routes all tables ==="
ip route show
ip route show table all | grep -E 'default|100' 
echo "=== per-iface ubus methods ==="
ubus -v list network.interface.vif0_net 2>&1 | head -20
echo "=== policy routing for vif0 ==="
ip rule add from 192.168.1.10 table 100 priority 100 2>/dev/null
ip route replace default via 192.168.1.1 dev phy1-sta0 table 100
ip rule show
echo "=== route get after policy ==="
ip route get 192.168.1.1 from 192.168.1.10
echo "=== ping source-bound after policy ==="
ping -c3 -W2 -I 192.168.1.10 192.168.1.1
echo "=== forced renew ==="
ubus call network.interface.vif0_net renew 2>&1 || ubus call network.interface renew '{"interface":"vif0_net"}' 2>&1
sleep 3
logread | grep 'vif0_net' | grep -vE 'DSCP|MLD' | tail -8
echo "=== assoc stability so far ==="
logread | grep -E 'deauth|disassoc|CTRL-EVENT-DISCONNECTED' | grep phy1-sta0 | tail -5
iwinfo phy1-sta0 assoclist | head -3
