#!/bin/ash
echo "=== power save state ==="
iw dev phy1-sta0 get power_save 2>&1
iw dev phy1-sta0 set power_save off 2>&1
echo "=== ping x5 via wifi after PS off ==="
ping -c5 -W2 -I phy1-sta0 192.168.1.1 2>&1 | tail -3
echo "=== wan default route now? ==="
ip route show table all | grep default
ifstatus wan 2>/dev/null | grep -E '"address"|"gateway"' | head -4
echo "=== create vif_1 (radio0 -> BPi own AP, for AP-restart sim) ==="
uci set wireless.vif_1=wifi-iface
uci set wireless.vif_1.device='radio0'
uci set wireless.vif_1.mode='sta'
uci set wireless.vif_1.network='vif1_net'
uci set wireless.vif_1.ssid='ImmortalWrt'
uci set wireless.vif_1.bssid='4A:66:D7:CA:28:2D'
uci set wireless.vif_1.encryption='none'
uci set wireless.vif_1.disabled='0'
uci set network.vif1_net=interface
uci set network.vif1_net.proto='dhcp'
uci set firewall.vif1_zone_cfg=zone
uci set firewall.vif1_zone_cfg.name='vif1'
uci set firewall.vif1_zone_cfg.network='vif1_net'
uci set firewall.vif1_zone_cfg.input='REJECT'
uci set firewall.vif1_zone_cfg.output='ACCEPT'
uci set firewall.vif1_zone_cfg.forward='REJECT'
uci set firewall.vif1_zone_fwd=forwarding
uci set firewall.vif1_zone_fwd.src='vif1'
uci set firewall.vif1_zone_fwd.dest='wan'
uci commit wireless
uci commit network
uci commit firewall
/etc/init.d/network reload
wifi reload
/etc/init.d/firewall reload
i=0
while [ $i -lt 30 ]; do
  if ifstatus vif1_net 2>/dev/null | grep -q '"address"'; then break; fi
  i=$((i+1)); sleep 2
done
echo "=== vif1 status ==="
ifstatus vif1_net | grep -E '"up"|"address"' | head -4
iwinfo phy0-sta0 assoclist 2>/dev/null | head -2
echo "=== vif0 untouched? ==="
ifstatus vif0_net | grep -E '"up"|"address"' | head -3
echo "=== log ==="
logread | grep -E 'phy0-sta0|vif1_net' | grep -vE 'DSCP|MLD' | tail -8
echo "=== start long-term monitor (detached) ==="
cat > /tmp/mon.sh <<'EOF'
#!/bin/ash
LOG=/root/vif_monitor.log
{
trap '' HUP
echo "=== monitor started $(date) ===" >> $LOG
logread -f | grep --line-buffered -E 'vif0_net|vif1_net|phy1-sta0|phy0-sta0' | grep --line-buffered -vE 'DSCP|MLD|PMKSA|DPP|CHIRP' >> $LOG &
while true; do
  ts=$(date '+%m-%d %H:%M:%S')
  a=$(iwinfo phy1-sta0 assoclist 2>/dev/null | head -1 | awk '{print $1" "$2}')
  [ -z "$a" ] && a="NOT-ASSOC"
  ipa=$(ifstatus vif0_net 2>/dev/null | grep '"address"' | head -1 | sed 's/.*"\([0-9.]*\)".*/\1/')
  p=$(ping -c3 -W2 -I phy1-sta0 192.168.1.1 2>&1 | grep -E 'packet loss|min/avg/max' | tr '\n' ' ')
  echo "$ts | assoc=$a | ip=${ipa:-none} | $p" >> $LOG
  sleep 60
done
} >> $LOG 2>&1 </dev/null &
echo "monitor pid started"
EOF
ash /tmp/mon.sh
sleep 2
head -3 /root/vif_monitor.log
