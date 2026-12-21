"""Run the BPI script with a simulated supplicant and IPv4 interface."""

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "firmware" / "vifleet-sta.sh"
SH = shutil.which("sh") or "C:/Program Files/Git/bin/sh.exe"
pytestmark = pytest.mark.skipif(not Path(SH).exists(), reason="POSIX shell unavailable")


def run_profile(
    mode="5220", *, section="vif_3", old="0", bssid="02:aa:bb:cc:dd:ee",
    hotplug=False, configured_frequency="", ready=True,
):
    # jsonfilter receives the mock ubus result already unwrapped.
    stubs = r"""
    jsonfilter() { cat; }
    flock() { echo waiting-for-slot >&2; }
    uci() {
        case "$*" in
            *"get wireless.vif_3.vifleet_scan_freq")
                [ -n "$configured_frequency" ] && echo "$configured_frequency";;
            *"get wireless.vif_3.bssid") echo "$configured_bssid";;
            *) return 1;;
        esac
    }
    ubus() {
        case "$*" in
            *"network.wireless status"*) echo "$section";;
            *"LIST_NETWORKS"*) printf 'network id\n17\tTest\t%s\t[CURRENT]\n' "$ap";;
            *"GET_NETWORK 17 scan_freq"*) echo FAIL;;
            *"STATUS"*) echo 'wpa_state=COMPLETED';;
            *"GET_NETWORK 17 disable_ht40"*) echo "$old";;
            *"GET_NETWORK 17 bssid"*) echo "$ap";;
            *"SET_NETWORK"*|*"REASSOCIATE"*|*"RECONNECT"*|*"DISCONNECT"*)
                echo "$*" >&2; echo OK;;
            *) exit 1;;
        esac
    }
    ip() { [ "$ready" = 1 ] && echo '    inet 192.168.1.2/24 scope global phy1-sta0'; }
    sleep() { :; }
    """
    return subprocess.run(
        [SH, "-s", "--", "phy1-sta0", *(["hotplug"] if hotplug else [bssid, mode])],
        input=(
            f"section={section}\nold={old}\nap=02:aa:bb:cc:dd:ee\n"
            f"configured_frequency={configured_frequency}\nconfigured_bssid={bssid}\n"
            f"ready={int(ready)}\n"
            + stubs + SCRIPT.read_text(encoding="utf-8")
        ),
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_profile_uses_actual_network_id_and_releases_scan_limit():
    result = run_profile()
    assert result.returncode == 0, result.stderr
    assert "SET_NETWORK 17 disable_ht40 1" in result.stderr
    assert "SET_NETWORK 17 scan_freq 5220" in result.stderr
    assert "SET_NETWORK 17 scan_freq 0" in result.stderr


def test_profile_does_not_disturb_other_networks_or_reconnect_twice():
    for result in (
        run_profile(section="other"),
        run_profile(bssid="02:aa:bb:cc:dd:ff"),
        run_profile(old="1"),
        run_profile(mode="2412"),
    ):
        assert "SET_NETWORK" not in result.stderr
        assert "DISCONNECT" not in result.stderr
        assert "REASSOCIATE" not in result.stderr


def test_profile_can_restore_automatic_width():
    result = run_profile("auto", old="1")
    assert result.returncode == 0, result.stderr
    assert "SET_NETWORK 17 disable_ht40 0" in result.stderr


def test_hotplug_connects_only_opted_in_clients():
    result = run_profile(hotplug=True, configured_frequency="5220")
    assert result.returncode == 0, result.stderr
    assert "DISCONNECT" in result.stderr
    assert result.stderr.index("DISCONNECT") < result.stderr.index("waiting-for-slot")
    assert result.stderr.index("waiting-for-slot") < result.stderr.index("RECONNECT")
    assert "SET_NETWORK 17 disable_ht40 1" in result.stderr
    for other in (
        run_profile(hotplug=True),
        run_profile(hotplug=True, configured_frequency="5220", bssid="02:aa:bb:cc:dd:ff"),
    ):
        assert "DISCONNECT" not in other.stderr
        assert "SET_NETWORK" not in other.stderr


def test_scan_limit_is_released_even_if_dhcp_times_out():
    result = run_profile(ready=False)
    assert result.returncode != 0
    assert "SET_NETWORK 17 scan_freq 0" in result.stderr
