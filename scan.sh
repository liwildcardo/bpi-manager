#!/bin/ash
# Scan both radios, print BSS | SSID | signal | encryption
for phy in phy0-ap0 phy1-ap0; do
  echo "===== $phy ====="
  iw dev "$phy" scan 2>/dev/null > /tmp/sc_$phy.txt
  awk -f /tmp/scan.awk /tmp/sc_$phy.txt | sort -u
done
