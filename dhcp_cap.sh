#!/bin/ash
echo "=== addrs ==="
ip addr show phy1-sta0 | grep -E 'inet |state'
ip addr show eth1 | grep inet
echo "=== udhcpc procs ==="
ps | grep udhcpc | grep -v grep
echo "=== tcpdump DHCP 12s on phy1-sta0 ==="
timeout 12 tcpdump -i phy1-sta0 -n -l 'port 67 or port 68' > /tmp/dhcp.cap 2>/tmp/dhcp.err &
sleep 13
cat /tmp/dhcp.cap
echo "--- err ---"
cat /tmp/dhcp.err
echo "=== assoc + ping now ==="
iwinfo phy1-sta0 assoclist | head -2
ping -c4 -W2 -I phy1-sta0 192.168.1.1 2>&1 | tail -3
echo "=== ifstatus ==="
ifstatus vif0_net | grep -E '"up"|"address"'
