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

# 2. Ensure uhttpd has ubus prefix configured (and the ubus plugin present —
#    without uhttpd-mod-ubus the /ubus endpoint 404s and the tool cannot connect)
UBUS_PREFIX=$(uci get uhttpd.main.ubus_prefix 2>/dev/null || echo "")
if [ "$UBUS_PREFIX" != "/ubus" ]; then
    echo "Configuring uhttpd ubus endpoint..."
    uci set uhttpd.main.ubus_prefix='/ubus'
    uci commit uhttpd
fi
if ! ls /usr/lib/uhttpd_ubus.so >/dev/null 2>&1; then
    echo "Installing uhttpd-mod-ubus..."
    apk add uhttpd-mod-ubus || echo "WARN: uhttpd-mod-ubus unavailable (no repo); /ubus will not work"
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

# Install curl for business-simulation downloads (offline from bundled .apk).
# Closure captured with `apk fetch -R curl` from the device's own feed:
#   curl -> libcurl4 -> libopenssl3 + libnghttp2-14 + zlib (+ libc/libpthread/
#   libgcc1, present on any running system). ca-bundle completes TLS trust.
# If apk names a missing dependency, run `apk fetch -R <name>` on a networked
# device and add that package to firmware/ + this list.
echo "Installing curl..."
apk add --no-network --allow-untrusted \
    /tmp/zlib-*.apk /tmp/ca-bundle-*.apk /tmp/libnghttp2-14-*.apk \
    /tmp/libc-*.apk /tmp/libpthread-*.apk /tmp/libgcc1-*.apk \
    /tmp/libopenssl3-*.apk /tmp/libcurl4-*.apk /tmp/curl-*.apk

echo ""
echo "Setup complete. BPi is ready for BPi VIF Manager."
echo "Connect from the GUI tool to http://<this-device-ip>/ubus"
