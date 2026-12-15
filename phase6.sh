#!/bin/ash
echo "===== A: can phy0-sta0 see the local AP? ====="
ip link set phy0-sta0 up 2>/dev/null
sleep 1
iw dev phy0-sta0 scan 2>/dev/null > /tmp/sA.txt
echo "scan lines: $(wc -l < /tmp/sA.txt)"
echo "own-bssid hits: $(grep -c '4a:66:d7:ca:28:2d' /tmp/sA.txt)"
grep -B3 'SSID: ImmortalWrt' /tmp/sA.txt | head -8
echo "--- link state ---"
iw dev phy0-sta0 link 2>&1 | head -3
echo "===== B: reproduce wireless restart + full DHCP capture ====="
tcpdump -i any -n -e -w /tmp/repro.pcap 'port 67 or port 68' 2>/tmp/repro.err &
TP=$!
sleep 1
wifi down
sleep 5
wifi up
echo "wifi bounced, watching lease up to 160s..."
i=0
while [ $i -lt 32 ]; do
  if ifstatus vif0_net 2>/dev/null | grep -q '"up": true'; then
    echo "LEASE_OK after $((i*5))s"
    break
  fi
  i=$((i+1))
  sleep 5
done
ifstatus vif0_net | grep -E '"up"|"address"' | head -3
sleep 2
kill $TP 2>/dev/null
wait $TP 2>/dev/null
echo "--- tcpdump err ---"
cat /tmp/repro.err
echo "--- captured DHCP frames ---"
tcpdump -r /tmp/repro.pcap -n -e 2>/dev/null | head -50
echo "--- netifd log ---"
logread | grep vif0_net | grep -vE 'DSCP|MLD' | tail -20
