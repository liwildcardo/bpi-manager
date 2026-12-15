#!/bin/ash
echo "=== vif1 full status ==="
ifstatus vif1_net
echo "=== phy0-sta0 assoc ==="
iwinfo phy0-sta0 assoclist 2>/dev/null | head -3
echo "=== log for vif1/phy0-sta0 ==="
logread | grep -E 'vif1_net|phy0-sta0' | grep -vE 'DSCP|MLD|PMKSA|DPP' | tail -25
echo "=== kill broken monitor ==="
kill $(ps | grep 'mon.sh\|logread -f' | grep -v grep | awk '{print $1}') 2>/dev/null
pkill -f 'logread -f' 2>/dev/null
echo done
