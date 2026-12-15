#!/bin/ash
echo "===== tools ====="
which setsid nohup 2>&1
echo "===== has wpa EVER tried phy0-sta0? ====="
logread | grep -E 'phy0-sta0' | grep -vE 'DSCP|MLD|netifd' | tail -15
echo "===== can phy0-sta0 SEE its own AP? fresh scan ====="
iw dev phy0-sta0 scan 2>/dev/null > /tmp/s0.txt
echo "scan lines: $(wc -l < /tmp/s0.txt)"
grep -c '4a:66:d7:ca:28:2d' /tmp/s0.txt
awk '/^BSS /{b=$2} /SSID:/{print b, substr($0,8)}' /tmp/s0.txt | grep -i immortal
echo "===== install monitor v2 (setsid, no --line-buffered) ====="
cat > /tmp/mon2.sh <<'EOF'
#!/bin/ash
LOG=/root/vif_monitor.log
echo "=== monitor v2 started $(date) ===" >> $LOG
logread -f | while IFS= read -r line; do
  case "$line" in
    *vif0_net*|*phy1-sta0*|*vif1_net*|*phy0-sta0*)
      case "$line" in
        *DPP*|*CHIRP*|*MLD*|*DSCP*|*PMKSA*|*dropbear*) ;;
        *) echo "$line" >> $LOG ;;
      esac
      ;;
  esac
done &
while true; do
  ts=$(date '+%m-%d %H:%M:%S')
  a=$(iwinfo phy1-sta0 assoclist 2>/dev/null | head -1 | awk '{print $1" "$2}')
  [ -z "$a" ] && a="NOT-ASSOC"
  ipa=$(ifstatus vif0_net 2>/dev/null | grep '"address"' | head -1 | sed 's/.*"\([0-9.]*\)".*/\1/')
  p=$(ping -c3 -W2 -I phy1-sta0 192.168.1.1 2>&1 | grep -E 'packet loss|min/avg/max' | tr '\n' ' ')
  echo "$ts | assoc=$a | ip=${ipa:-none} | $p" >> $LOG
  sleep 60
done
EOF
if which setsid >/dev/null 2>&1; then
  setsid ash /tmp/mon2.sh </dev/null >/dev/null 2>&1
else
  nohup ash /tmp/mon2.sh </dev/null >/dev/null 2>&1 &
fi
sleep 2
ps | grep 'mon2' | grep -v grep
echo "===== wait 65s for first v2 sample ====="
sleep 65
tail -3 /root/vif_monitor.log
echo "===== full DHCP broadcast cycle under -i any capture ====="
tcpdump -i any -n -e -w /tmp/dhcp2.pcap 'port 67 or port 68' 2>/tmp/td2.err &
TP=$!
sleep 1
ifdown vif0_net
sleep 3
ifup vif0_net
sleep 30
kill $TP 2>/dev/null
wait $TP 2>/dev/null
cat /tmp/td2.err
tcpdump -r /tmp/dhcp2.pcap -n -e 2>/dev/null | head -30
echo "===== log during cycle ====="
logread | grep vif0_net | grep -vE 'DSCP|MLD' | tail -12
echo "===== final ====="
ifstatus vif0_net | grep -E '"up"|"address"'
