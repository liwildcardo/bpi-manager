#!/bin/ash
# Test VIF: replicate the tool's _configure_vif for index 0 on radio1
# target: TP-Link_92C0 BSSID 8C:86:DD:48:92:C2 (5G), WPA2/WPA3
set -x
uci set wireless.vif_0=wifi-iface
uci set wireless.vif_0.device='radio1'
uci set wireless.vif_0.mode='sta'
uci set wireless.vif_0.network='vif0_net'
uci set wireless.vif_0.ssid='TP-Link_92C0'
uci set wireless.vif_0.bssid='8C:86:DD:48:92:C2'
uci set wireless.vif_0.encryption='sae-mixed'
uci set wireless.vif_0.key='G5vr4azkM7'
uci set wireless.vif_0.disabled='0'
uci set network.vif0_net=interface
uci set network.vif0_net.proto='dhcp'
uci set firewall.vif0_zone_cfg=zone
uci set firewall.vif0_zone_cfg.name='vif0'
uci set firewall.vif0_zone_cfg.network='vif0_net'
uci set firewall.vif0_zone_cfg.input='REJECT'
uci set firewall.vif0_zone_cfg.output='ACCEPT'
uci set firewall.vif0_zone_cfg.forward='REJECT'
uci set firewall.vif0_zone_fwd=forwarding
uci set firewall.vif0_zone_fwd.src='vif0'
uci set firewall.vif0_zone_fwd.dest='wan'
uci commit wireless
uci commit network
uci commit firewall
echo "=== config committed, wifi reload ==="
wifi reload
echo "=== reload issued ==="
