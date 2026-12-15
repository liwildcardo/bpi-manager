#!/bin/ash
echo "=== vif0 now ==="
ifstatus vif0_net | grep -E '"up"|"address"'
echo "=== monitor alive? ==="
ps | grep -c 'while' 2>/dev/null
ps | grep 'mon' | grep -v grep
wc -l /root/vif_monitor.log 2>/dev/null
tail -3 /root/vif_monitor.log 2>/dev/null
echo "=== ip_forward / nft vif0 zone ==="
cat /proc/sys/net/ipv4/ip_forward
nft list ruleset 2>/dev/null | grep -E 'iifname "phy1-sta0"|iifname "vif0|chain input' | head -10
echo "=== capture DHCP with visible stderr ==="
tcpdump -i phy1-sta0 -n -e -w /tmp/dhcp.pcap 'port 67 or port 68 or arp' 2>/tmp/tcpdump.err &
TP=$!
sleep 1
ifdown vif0_net
sleep 2
ifup vif0_net
sleep 22
kill $TP 2>/dev/null
wait $TP 2>/dev/null
echo "--- tcpdump stderr ---"
cat /tmp/tcpdump.err
echo "--- packets ---"
tcpdump -r /tmp/dhcp.pcap -n -e 2>/dev/null | head -40
echo "=== final ==="
ifstatus vif0_net | grep -E '"up"|"address"'
logread | grep vif0_net | tail -4
