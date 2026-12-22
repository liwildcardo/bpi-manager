"""Apply the opt-in STA settings through a single SSH command."""

from __future__ import annotations

import shlex

from bpi_vif_manager.models import VifConfig


class StaProfileError(Exception):
    """The router could not apply the requested compatibility mode."""


def sta_profile_command(config: VifConfig) -> str:
    """Target the app's logical interface and verify its MAC before writing."""
    args = {
        "network": config.network_name,
        "mac": config.macaddr.lower(),
        "bssid": config.bssid.lower(),
        "freq": str(config.compat_frequency),
    }
    return "\n".join(f"{key}={shlex.quote(value)}" for key, value in args.items()) + _APPLY


_APPLY = r'''
fail() { printf '%s\n' "$*" >&2; exit 1; }
ctrl() {
    ubus -t 2 call "wpa_supplicant.$dev" control "{\"command\":\"$*\"}" 2>/dev/null |
        jsonfilter -e '@.result' 2>/dev/null
}

id=
for i in 1 2 3 4 5 6 7 8 9 10; do
    dev=$(ubus -t 2 call "network.interface.$network" status 2>/dev/null |
        jsonfilter -e '@.device' 2>/dev/null) || dev=
    case "$dev" in
        ''|*[!a-zA-Z0-9_.-]*) ;;
        *)
            if [ "$(cat "/sys/class/net/$dev/address" 2>/dev/null)" = "$mac" ]; then
                id=$(ctrl LIST_NETWORKS | awk -F '\t' 'NR > 1 && $4 !~ /DISABLED/ { print $1 }')
                [ -z "$id" ] || break
            fi
            ;;
    esac
    sleep 1
done
case "$id" in ''|*[!0-9]*) fail "No single enabled supplicant network for $network" ;; esac
matches_station() {
    [ "$(cat "/sys/class/net/$dev/address" 2>/dev/null)" = "$mac" ] &&
        [ "$(ctrl GET_NETWORK "$id" bssid | tr 'A-F' 'a-f')" = "$bssid" ]
}
matches_station || fail "Station identity changed on $network"
old=$(ctrl GET_NETWORK "$id" disable_ht40)
case "$old" in
    1) exit 0 ;;
    0) ;;
    *) fail "Firmware does not expose disable_ht40 on $dev" ;;
esac

scan_set=0
width_set=0
applied=0
cleanup() {
    if [ "$scan_set" = 0 ] && [ "$width_set" = 0 ]; then return; fi
    matches_station || return
    if [ "$scan_set" = 1 ]; then ctrl SET_NETWORK "$id" scan_freq 0 >/dev/null; fi
    if [ "$width_set" = 1 ] && [ "$applied" = 0 ]; then
        ctrl SET_NETWORK "$id" disable_ht40 "$old" >/dev/null
        ctrl REASSOCIATE >/dev/null
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
# Remove our scan restriction after the first association attempt.
if [ "$(ctrl GET_NETWORK "$id" scan_freq)" = FAIL ] &&
    [ "$(ctrl SET_NETWORK "$id" scan_freq "$freq")" = OK ]; then
    scan_set=1
fi
[ "$(ctrl SET_NETWORK "$id" disable_ht40 1)" = OK ] || fail "20 MHz request rejected on $dev"
width_set=1
[ "$(ctrl REASSOCIATE)" = OK ] || fail "Reassociation request rejected on $dev"
for i in 1 2 3 4 5 6; do
    sleep 1
    if ctrl STATUS | grep -qx 'wpa_state=COMPLETED'; then
        if iw dev "$dev" info | grep -q 'width: 20 MHz'; then
            applied=1
            exit 0
        fi
    fi
done
# DHCP and further association retries belong to the normal create flow.
if ctrl STATUS | grep -qx 'wpa_state=COMPLETED'; then
    fail "Associated station $dev did not negotiate 20 MHz"
fi
applied=1
'''
