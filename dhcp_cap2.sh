#!/bin/ash
echo "=== PS state ==="
iw dev phy1-sta0 get power_save 2>&1
echo "=== who holds 192.168.1.10 ==="
ip addr show | grep 192.168.1.10 || echo none
echo "=== static-IP bisect: does unicast work at all? ==="
ip addr add 192.168.1.10/24 dev phy1-sta0 2>&1
sleep 1
ping -c3 -W2 -I 192.168.1.10 192.168.1.1 2>&1 | tail -3
ip addr del 192.168.1.10/24 dev phy1-sta0 2>&1
echo "=== full DHCP cycle under capture ==="
tcpdump -i phy1-sta0 -n -e -l 'port 67 or port 68 or arp' > /tmp/cap2.txt 2>/dev/null &
TP=$!
ifdown vif0_net
sleep 2
ifup vif0_net
sleep 25
kill $TP 2>/dev/null
wait $TP 2>/dev/null
cat /tmp/cap2.txt
echo "=== netifd log ==="
logread | grep vif0_net | grep -vE 'DSCP|MLD' | tail -10
echo "=== final status ==="
ifstatus vif0_net | grep -E '"up"|"address"'
