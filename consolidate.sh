#!/bin/ash
echo "===== monitor log (all) ====="
cat /root/vif_monitor.log
echo "===== renew/disconnect events since start ====="
logread | grep -E 'sending renew|lease of|CTRL-EVENT-DISCONNECTED|deauthenticating|link connectivity loss' | grep -vE 'DPP|CHIRP'
echo "===== station dump ====="
iw dev phy1-sta0 station dump 2>/dev/null | grep -E 'signal|rx drop|tx drop|tx retries|connected time|inactive' | head -12
echo "===== ping 10x via VIF (policy routed) ====="
ping -c10 -i0.4 -W2 -I 192.168.1.10 223.5.5.5 2>&1 | tail -4
echo "===== ping gateway 10x ====="
ping -c10 -i0.4 -W2 -I 192.168.1.10 192.168.1.1 2>&1 | tail -4
echo "===== routes/rules now ====="
ip route show
ip rule show
echo "===== wan default? ====="
ip route show table all | grep default
echo "===== vif status ====="
ifstatus vif0_net | grep -E '"up"|"address"|"lease"'
ifstatus vif1_net | grep -E '"up"|"address"'
