"""Exercise the command sent over SSH on a router with no installed hook."""

import shutil
import subprocess
from pathlib import Path

import pytest

from bpi_vif_manager.models import VifConfig
from bpi_vif_manager.sta_compat import sta_profile_command

SH = shutil.which("sh") or "C:/Program Files/Git/bin/sh.exe"
pytestmark = pytest.mark.skipif(not Path(SH).exists(), reason="POSIX shell unavailable")


def run_profile(*, actual_mac="02:00:00:11:22:33", old="0", width=20, reassociate="OK",
                supplicant_ready=True):
    config = VifConfig(3, "radio0", "Test", "02:aa:bb:cc:dd:ee", "none", "",
                       "02:00:00:11:22:33", 5220)
    stubs = r"""
    exec 3>&2
    jsonfilter() {
        value=$(command cat)
        if [ -z "$value" ]; then
            echo 'Failed to parse JSON data: unexpected end of data' >&2
            return 1
        fi
        printf '%s\n' "$value"
    }
    cat() {
        case "$1" in
            /sys/class/net/wlan-test/address) echo "$actual_mac";;
            *) return 1;;
        esac
    }
    ubus() {
        case "$*" in
            *"network.interface.vif3_net status"*) echo wlan-test;;
            *"wpa_supplicant.wlan-test"*"LIST_NETWORKS"*)
                [ "$supplicant_ready" = 1 ] || return 1
                printf 'network id\n17\tTest\t02:aa:bb:cc:dd:ee\t[CURRENT]\n';;
            *"GET_NETWORK 17 scan_freq"*) echo FAIL;;
            *"STATUS"*) echo 'wpa_state=COMPLETED';;
            *"GET_NETWORK 17 disable_ht40"*) echo "$old";;
            *"GET_NETWORK 17 bssid"*) echo '02:aa:bb:cc:dd:ee';;
            *"SET_NETWORK"*) echo "$*" >&3; echo OK;;
            *"REASSOCIATE"*) echo "$*" >&3; echo "$reassociate";;
            *) return 1;;
        esac
    }
    iw() { echo "width: $width MHz"; }
    sleep() { :; }
    """
    return subprocess.run(
        [SH, "-s"],
        input=(
            f"actual_mac={actual_mac}\nold={old}\nwidth={width}\nreassociate={reassociate}\n"
            f"supplicant_ready={int(supplicant_ready)}\n"
            + stubs
            + sta_profile_command(config)
        ),
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_profile_resolves_device_and_network_id_dynamically():
    result = run_profile()
    assert result.returncode == 0, result.stderr
    assert "wpa_supplicant.wlan-test" in result.stderr
    assert "SET_NETWORK 17 disable_ht40 1" in result.stderr
    assert "SET_NETWORK 17 scan_freq 5220" in result.stderr
    assert "SET_NETWORK 17 scan_freq 0" in result.stderr


def test_profile_skips_reassociation_if_already_applied():
    result = run_profile(old="1")
    assert result.returncode == 0
    assert "SET_NETWORK" not in result.stderr
    assert "REASSOCIATE" not in result.stderr


def test_profile_reports_only_one_error_when_supplicant_is_unavailable():
    result = run_profile(supplicant_ready=False)
    assert result.returncode != 0
    assert result.stderr.strip() == "No single enabled supplicant network for vif3_net"


@pytest.mark.parametrize("kwargs", [
    {"actual_mac": "02:00:00:11:22:44"},
    {"old": "FAIL"},
])
def test_profile_refuses_to_change_wrong_or_unsupported_station(kwargs):
    result = run_profile(**kwargs)
    assert result.returncode != 0
    assert "SET_NETWORK" not in result.stderr


@pytest.mark.parametrize("kwargs", [{"reassociate": "FAIL"}, {"width": 160}])
def test_profile_restores_runtime_settings_on_failure(kwargs):
    result = run_profile(**kwargs)
    assert result.returncode != 0
    assert "SET_NETWORK 17 scan_freq 0" in result.stderr
    assert "SET_NETWORK 17 disable_ht40 0" in result.stderr
