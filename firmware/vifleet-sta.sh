#!/bin/sh
# Apply a client-only runtime profile on a BPI-R3 Mini.
# Usage: sh vifleet-sta.sh phy1-sta0 <pinned-bssid> <5GHz-MHz|auto>
# Install per-client support: sh vifleet-sta.sh install

fail() { echo "vifleet-sta: $*" >&2; exit 1; }
dev=$1

if [ "$dev" = install ]; then
    [ "$#" -eq 1 ] || fail "use install with no BSSID or frequency"
    [ "$(uci -q get wireless.radio1.band)" = 5g ] || fail "requires a 5 GHz radio1"
    hook=/etc/hotplug.d/net/95-vifleet-sta
    worker=/etc/vifleet-sta.sh
    for tool in flock ubus uci jsonfilter logger; do
        command -v "$tool" >/dev/null || fail "missing $tool"
    done
    umask 077
    worker_tmp=$(mktemp /etc/.vifleet-sta.XXXXXX) || fail "cannot stage worker"
    hook_tmp=$(mktemp /etc/hotplug.d/.vifleet-sta.XXXXXX) || {
        rm -f "$worker_tmp"
        fail "cannot stage net hook"
    }
    trap 'rm -f "$worker_tmp" "$hook_tmp"' EXIT
    cp "$0" "$worker_tmp" || fail "cannot stage worker"
    cat > "$hook_tmp" <<'HOOK'
# vifleet-sta per-client v1
case "$ACTION:$INTERFACE" in
    add:phy1-sta[0-9]*)
        # Wait outside hotplug-call. Never block the event that creates the STA.
        (
            ubus -t 15 wait_for "wpa_supplicant.$INTERFACE" || exit 0
            sleep 1
            exec 9>/var/lock/vifleet-sta.lock
            [ "$(cat "/sys/class/net/$INTERFACE/ifindex" 2>/dev/null)" = "$IFINDEX" ] || exit 0
            sh /etc/vifleet-sta.sh "$INTERFACE" hotplug
        ) </dev/null 2>&1 | logger -t vifleet-sta &
        ;;
esac
HOOK
    [ -s "$hook_tmp" ] &&
        mv -f "$worker_tmp" "$worker" && mv -f "$hook_tmp" "$hook" ||
        fail "cannot install per-client profile"
    echo "Installed per-client profile support"
    exit 0
fi

case "${dev#phy1-sta}" in ''|*[!0-9]*) fail "expected phy1-staN" ;; esac
case "$dev" in phy1-sta*) ;; *) fail "expected phy1-staN" ;; esac
section=$(ubus call network.wireless status '{"device":"radio1"}' |
    jsonfilter -e "@.radio1.interfaces[@.ifname=\"$dev\"].section")
echo "$section" | grep -Eq '^vif_[0-9]+$' || fail "$dev is not a managed VIF"

if [ "$2" = hotplug ]; then
    # Unmarked VIFs use the firmware defaults, including those on the same AP.
    freq=$(uci -q get "wireless.$section.vifleet_scan_freq") || exit 0
    target=$(uci -q get "wireless.$section.bssid") || fail "missing BSSID on $dev"
else
    [ "$#" -eq 3 ] || fail "expected interface, BSSID and frequency or auto"
    target=$2
    freq=$3
fi
target=$(printf '%s' "$target" | tr 'A-F' 'a-f')
case "$target" in *[!0-9a-f:]*) fail "invalid BSSID" ;; esac
printf '%s\n' "$target" | grep -Eq '^([0-9a-f]{2}:){5}[0-9a-f]{2}$' || fail "invalid BSSID"
case "$freq" in
    auto) limit=0 ;;
    5[0-8][0-9][05]) limit=1 ;;
    *) fail "expected a 5 GHz frequency in MHz or auto" ;;
esac

ctrl() {
    ubus -t 3 call "wpa_supplicant.$dev" control "{\"command\":\"$*\"}" |
        jsonfilter -e '@.result'
}
id=$(ctrl LIST_NETWORKS | awk -F '\t' 'NR > 1 && $4 !~ /DISABLED/ { print $1 }')
case "$id" in ''|*[!0-9]*) fail "expected one enabled network on $dev" ;; esac
[ "$(ctrl GET_NETWORK "$id" bssid)" = "$target" ] || fail "BSSID mismatch on $dev"
old=$(ctrl GET_NETWORK "$id" disable_ht40)
case "$old" in 0|1) ;; *) fail "unsupported supplicant" ;; esac

if [ "$old" = "$limit" ]; then
    echo "$dev already configured"
    exit 0
fi

# Only narrow the initial scan. A later channel change must remain discoverable.
cleanup() {
    if [ "$reset_scan" = 1 ]; then
        [ "$(ctrl SET_NETWORK "$id" scan_freq 0)" = OK ] || echo "scan reset failed" >&2
    fi
    if [ "$resume" = 1 ] && [ "$(ctrl GET_NETWORK "$id" bssid)" = "$target" ]; then
        ctrl RECONNECT >/dev/null
    fi
}
reset_scan=0
resume=0
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
connect=REASSOCIATE
if [ "$2" = hotplug ] && [ "$limit" = 1 ]; then
    # A second station at 160 MHz stalls even the first station's DHCP.
    # Pause before queuing, then let one new station at a time acquire a lease.
    [ "$(ctrl DISCONNECT)" = OK ] || fail "cannot pause $dev"
    resume=1
    flock -x 9 || fail "cannot lock station setup"
    [ "$(ctrl GET_NETWORK "$id" bssid)" = "$target" ] || fail "station replaced"
    connect=RECONNECT
fi
if [ "$limit" = 1 ] && [ "$(ctrl GET_NETWORK "$id" scan_freq)" = FAIL ]; then
    [ "$(ctrl SET_NETWORK "$id" scan_freq "$freq")" = OK ] || fail "scan_freq failed"
    reset_scan=1
fi
[ "$(ctrl SET_NETWORK "$id" disable_ht40 "$limit")" = OK ] || fail "width change failed"
if [ "$(ctrl "$connect")" != OK ]; then
    ctrl SET_NETWORK "$id" disable_ht40 "$old" >/dev/null
    fail "reassociation failed"
fi
resume=0
for attempt in $(seq 1 25); do
    sleep 1
    ctrl STATUS | grep -qx 'wpa_state=COMPLETED' || continue
    ip -4 addr show dev "$dev" | grep -q 'inet ' || continue
    echo "$dev associated with IPv4"
    exit 0
done
fail "$dev still waiting for association or DHCP"
