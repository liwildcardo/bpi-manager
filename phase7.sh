#!/bin/ash
echo "=== start DHCP text capture, then full wifi restart ==="
tcpdump -i any -nn -l 'port 67 or port 68' > /tmp/dhcp7.txt 2>/tmp/dhcp7.err &
TP=$!
sleep 1
wifi down
sleep 5
wifi up
echo "wifi bounced, waiting for lease (max 200s)..."
i=0
LEASE_AT=""
while [ $i -lt 40 ]; do
  if ifstatus vif0_net 2>/dev/null | grep -q '"up": true'; then
    LEASE_AT=$(date '+%H:%M:%S')
    echo "LEASE_OBTAINED at $LEASE_AT after $((i*5))s"
    break
  fi
  i=$((i+1))
  sleep 5
done
[ -z "$LEASE_AT" ] && echo "NO_LEASE within 200s"
sleep 2
kill $TP 2>/dev/null
wait $TP 2>/dev/null
echo "=== tcpdump err ==="
cat /tmp/dhcp7.err
echo "=== captured DHCP messages ==="
cat /tmp/dhcp7.txt
echo "=== netifd log ==="
logread | grep vif0_net | grep -vE 'DSCP|MLD' | tail -25
echo "=== final ==="
ifstatus vif0_net | grep -E '"up"|"address"' | head -3
