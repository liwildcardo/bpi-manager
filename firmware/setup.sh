#!/bin/sh
# BPi VIF Manager - BPi-side configuration script
# Run this on the BPi R3 Mini to prepare it for the GUI tool.

set -e

echo "=== BPi VIF Manager Setup ==="

# 1. Ensure rpcd is configured with root password
if ! uci get rpcd.@login[0] >/dev/null 2>&1; then
    echo "Configuring rpcd..."
    uci add rpcd login
    uci set rpcd.@login[-1].username='root'
fi

# 2. Ensure uhttpd has ubus prefix configured
UBUS_PREFIX=$(uci get uhttpd.main.ubus_prefix 2>/dev/null || echo "")
if [ "$UBUS_PREFIX" != "/ubus" ]; then
    echo "Configuring uhttpd ubus endpoint..."
    uci set uhttpd.main.ubus_prefix='/ubus'
    uci commit uhttpd
fi

# 3. Ensure LAN firewall allows HTTP (port 80)
if ! uci show firewall | grep -q "Allow-HTTP-LAN"; then
    echo "Adding firewall rule for HTTP access..."
    uci add firewall rule
    uci set firewall.@rule[-1].name='Allow-HTTP-LAN'
    uci set firewall.@rule[-1].src='lan'
    uci set firewall.@rule[-1].dest_port='80'
    uci set firewall.@rule[-1].proto='tcp'
    uci set firewall.@rule[-1].target='ACCEPT'
    uci commit firewall
fi

# 4. Restart services
echo "Restarting services..."
/etc/init.d/uhttpd restart
/etc/init.d/firewall restart
/etc/init.d/rpcd restart

# Install tcpdump for packet capture (offline from bundled .apk)
echo "Installing tcpdump..."
apk add --no-network --allow-untrusted /tmp/libpcap1-*.apk /tmp/tcpdump-mini-*.apk

echo ""
echo "Setup complete. BPi is ready for BPi VIF Manager."
echo "Connect from the GUI tool to http://<this-device-ip>/ubus"
