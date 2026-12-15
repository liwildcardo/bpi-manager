#!/bin/ash
echo "=== wifi usage ==="
wifi 2>&1 | head -8
echo "=== bounce radio0 ==="
wifi down radio0 2>&1
sleep 3
wifi up radio0 2>&1
sleep 12
echo "=== after bounce ==="
logread | grep -E 'phy0-sta0|radio0' | grep -vE 'DSCP|MLD|PMKSA|DPP' | tail -25
echo "=== assoc ==="
iwinfo phy0-sta0 assoclist 2>/dev/null | head -3
echo "=== ifstatus vif1 ==="
ifstatus vif1_net | grep -E '"up"|"address"'
echo "=== vif0 survived? ==="
ifstatus vif0_net | grep -E '"up"|"address"'
