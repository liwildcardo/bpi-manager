"""Monitor sampling tests: probe parsing, SQLite store and the sampler thread.

The first nine cases are the plan's Task 4 smoke tests; the rest pin the
interfaces and invariants from the brief (batch-command quoting, per-interface
attribution, probe failure -> None fields, scope/connected filtering, netdev
byte deltas, prune idempotency, meta persistence and the never-crash run loop).
"""

from __future__ import annotations

import shlex
import sqlite3
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from bpi_vif_manager.webapp import probes
from bpi_vif_manager.webapp.events import EventBus
from bpi_vif_manager.webapp.monitor import SAMPLE_COLUMNS, MonitorSampler, MonitorStore
from bpi_vif_manager.webapp.probes import (
    ProbeTargets,
    build_batch_command,
    parse_batch_output,
    parse_netdev,
    parse_ping,
    parse_station_dump,
)

DAY_S = 86400.0
PROBE_KEYS = (
    "ping_dut_rtt",
    "ping_dut_loss",
    "ping_wan_rtt",
    "ping_wan_loss",
    "dns_ok",
    "dns_ms",
    "http_code",
    "http_ms",
)


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------


def _sample(**overrides) -> dict:
    row = {
        "ts": 0.0,
        "device_id": "a",
        "device_host": "192.168.1.1",
        "device_name": "router-a",
        "client_type": "wireless",
        "index": 0,
        "iface": "phy1-sta0",
        "mac": "02:00:00:00:00:01",
        "state": "online",
        "ip": "10.0.0.2",
    }
    row.update(overrides)
    return row


@pytest.fixture
def store(tmp_path):
    s = MonitorStore(tmp_path / "monitor.sqlite")
    yield s
    s.close()


@dataclass
class _FakeRecord:
    id: str
    host: str
    name: str = ""


class _FakeVifManager:
    def __init__(self, netdevs: dict[int, str]) -> None:
        self.netdevs = dict(netdevs)

    def get_vif_netdevs(self) -> dict[int, str]:
        return dict(self.netdevs)


class _FakeSession:
    """Just enough DeviceSession surface for the sampler (cached views + manager)."""

    def __init__(
        self,
        device_id: str,
        *,
        host: str = "192.168.1.1",
        username: str = "root",
        connected: bool = True,
        vif_statuses: list[dict] | None = None,
        wired_statuses: list[dict] | None = None,
        netdevs: dict[int, str] | None = None,
    ) -> None:
        self.device_id = device_id
        self.host = host
        self.username = username
        self.manager = _FakeVifManager(netdevs or {}) if connected else None
        self._vif_statuses = list(vif_statuses or [])
        self._wired_statuses = list(wired_statuses or [])

    def cached_vif_statuses(self) -> list[dict]:
        return list(self._vif_statuses)

    def cached_wired_statuses(self) -> list[dict]:
        return list(self._wired_statuses)


class _FakeFleet:
    def __init__(self, events, sessions, records=None, scope_ids=None) -> None:
        self.events = events
        self._sessions = dict(sessions)
        self._records = dict(records or {})
        self._scope = list(scope_ids if scope_ids is not None else sessions)

    def scope(self) -> list[str]:
        return list(self._scope)

    def session(self, device_id: str) -> _FakeSession:
        return self._sessions[device_id]

    def get(self, device_id: str) -> _FakeRecord:
        if device_id not in self._records:
            raise KeyError(device_id)
        return self._records[device_id]


class _RecordingBus(EventBus):
    """Real EventBus that also keeps every published event in a list."""

    def __init__(self) -> None:
        super().__init__()
        self.published: list[dict] = []

    def publish(self, event: dict) -> None:
        self.published.append(event)
        super().publish(event)


def _vif_status(index=0, *, state="online", bssid="aa:bb:cc:dd:ee:ff", ip="10.0.0.2") -> dict:
    return {
        "index": index,
        "radio_name": "radio1",
        "ssid": "test",
        "bssid": bssid,
        "ip_address": ip,
        "state": state,
        "macaddr": "02:00:00:00:00:01",
        "band": "5g",
    }


def _wired_status(index=0, *, state="online", ip="10.0.1.2") -> dict:
    return {
        "index": index,
        "macaddr": "02:00:00:00:00:02",
        "vlan_id": None,
        "ip_address": ip,
        "state": state,
    }


def _probe_payload(**overrides) -> dict:
    data = {
        "tx_rate": 866.7,
        "rx_rate": 433.3,
        "rssi": -52,
        "ping_dut_rtt": 1.5,
        "ping_dut_loss": 0.0,
        "ping_wan_rtt": None,
        "ping_wan_loss": 1.0,
        "dns_ok": True,
        "dns_ms": 12.0,
        "http_code": 200,
        "http_ms": 23.0,
        "rx_bytes": 5000,
        "tx_bytes": 7000,
    }
    data.update(overrides)
    return data


def _ping_ok(avg: str = "2.345") -> str:
    return (
        "PING 10.0.0.1 (10.0.0.1) 56(84) bytes of data.\n"
        "64 bytes from 10.0.0.1: icmp_seq=1 ttl=64 time=1.23 ms\n"
        "\n--- 10.0.0.1 ping statistics ---\n"
        "1 packets transmitted, 1 received, 0% packet loss, time 0ms\n"
        f"rtt min/avg/max/mdev = 1.234/{avg}/3.456/0.500 ms\n"
    )


def _ping_loss() -> str:
    return (
        "PING 223.5.5.5 (223.5.5.5) 56(84) bytes of data.\n"
        "\n--- 223.5.5.5 ping statistics ---\n"
        "1 packets transmitted, 0 received, 100% packet loss, time 1001ms\n"
    )


def _station_dump() -> str:
    return (
        "Station aa:bb:cc:dd:ee:ff (on phy1-sta0)\n"
        "\tsignal:  \t-52 [-55, -58] dBm\n"
        "\tsignal avg:\t-53 [-56, -60] dBm\n"
        "\ttx bitrate:\t866.7 MBit/s VHT-MCS 9 80MHz VHT-NSS 2\n"
        "\trx bitrate:\t433.3 MBit/s VHT-MCS 9 40MHz VHT-NSS 2\n"
    )


def _batch_output() -> str:
    """Synthetic stdout of build_batch_command for phy1-sta0 + wcl0."""
    parts = [
        "@@phy1-sta0",
        _station_dump(),
        "#DUT",
        _ping_ok(),
        "#WAN",
        _ping_loss(),
        "#DNS",
        "DNS 0 12",
        "#HTTP",
        "200 0.123456",
        "@@wcl0",
        "#DUT",
        _ping_ok("1.0"),
        "#WAN",
        _ping_loss(),
        "##NETDEV",
        "Inter-|   Receive                                                |  Transmit",
        " face |bytes    packets errs drop fifo frame compressed multicast"
        "|bytes    packets errs drop fifo colls carrier compressed",
        "phy1-sta0: 5000 50 0 0 0 0 0 0 7000 70 0 0 0 0 0 0",
        "  wcl0: 8000 80 0 0 0 0 0 0 9000 90 0 0 0 0 0 0",
        "  eth0: 1000 10 0 0 0 0 0 0 2000 20 0 0 0 0 0 0",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# probes.py — parsers
# ---------------------------------------------------------------------------


def test_parse_ping_success():
    text = (
        "1 packets transmitted, 1 received, 0% packet loss, time 0ms\n"
        "rtt min/avg/max/mdev = 1.234/2.345/3.456/0.500 ms\n"
    )
    rtt, loss = parse_ping(text)
    assert rtt == pytest.approx(2.345)
    assert loss == 0.0


def test_parse_ping_total_loss():
    text = "2 packets transmitted, 0 received, 100% packet loss, time 1001ms\n"
    assert parse_ping(text) == (None, 1.0)


def test_parse_ping_busybox_round_trip_and_partial_loss():
    text = (
        "2 packets transmitted, 1 packets received, 50% packet loss\n"
        "round-trip min/avg/max = 1.0/4.5/8.0 ms\n"
    )
    rtt, loss = parse_ping(text)
    assert rtt == pytest.approx(4.5)
    assert loss == 0.5
    assert parse_ping("") == (None, None)


def test_parse_netdev():
    text = (
        "Inter-|   Receive                                                |  Transmit\n"
        " face |bytes    packets errs drop fifo frame compressed multicast"
        "|bytes    packets errs drop fifo colls carrier compressed\n"
        "  eth0: 1000 10 0 0 0 0 0 0 2000 20 0 0 0 0 0 0\n"
    )
    assert parse_netdev(text) == {"eth0": (1000, 2000)}
    assert parse_netdev("") == {}


def test_parse_station_dump():
    text = (
        "Station aa:bb:cc:dd:ee:ff (on phy1-sta0)\n"
        "\tsignal:  \t-52 [-55, -58] dBm\n"
        "\tsignal avg:\t-53 [-56, -60] dBm\n"
        "\ttx bitrate:\t866.7 MBit/s VHT-MCS 9 80MHz VHT-NSS 2\n"
        "\trx bitrate:\t433.3 MBit/s VHT-MCS 9 40MHz VHT-NSS 2\n"
        "\ttx failed:\t0\n"
    )
    parsed = parse_station_dump(text)
    assert parsed["rssi"] == -52
    assert parsed["tx_rate"] == 866.7
    assert parsed["rx_rate"] == 433.3
    # "signal avg" is not the instantaneous RSSI; missing lines are None.
    assert parse_station_dump("\tsignal avg:\t-53 dBm\n")["rssi"] is None
    assert parse_station_dump("") == {"tx_rate": None, "rx_rate": None, "rssi": None}


# ---------------------------------------------------------------------------
# probes.py — batch command / batch output / probe_device
# ---------------------------------------------------------------------------


def test_build_batch_command_contains_probes_and_quotes_values():
    targets = ProbeTargets(
        dut="", wan="8.8.8.8", dns="example.com", http_url="http://example.com/health"
    )
    clients = [("phy1-sta0", "aa:bb:cc:dd:ee:ff"), ("wcl0", "192.168.1.100")]
    cmd = build_batch_command(targets, clients)
    lines = cmd.splitlines()

    # Per-iface sections and their probes, in client order, netdev last.
    assert "echo @@phy1-sta0" in lines
    assert "echo @@wcl0" in lines
    assert "echo '#DUT'" in lines and "echo '#WAN'" in lines
    assert "echo '#DNS'" in lines and "echo '#HTTP'" in lines
    assert "echo '##NETDEV'" in lines
    assert lines[-1] == "cat /proc/net/dev"
    assert cmd.index("@@phy1-sta0") < cmd.index("@@wcl0") < cmd.index("##NETDEV")

    assert "iw dev phy1-sta0 station dump 2>/dev/null" in lines
    assert "ping -I phy1-sta0 -c 1 -W 1 aa:bb:cc:dd:ee:ff 2>/dev/null" in lines
    assert "ping -I phy1-sta0 -c 1 -W 1 8.8.8.8 2>/dev/null" in lines
    assert "ping -I wcl0 -c 1 -W 1 192.168.1.100 2>/dev/null" in lines
    # One DNS lookup per client iface, the domain resolved by the default resolver.
    dns_lines = [line for line in lines if line.startswith("nslookup ")]
    assert dns_lines == ["nslookup example.com >/dev/null 2>&1"] * 2

    # One HTTP probe per client interface, bound to that interface.
    curl_lines = [line for line in lines if line.startswith("curl ")]
    assert len(curl_lines) == 2
    curl = next(line for line in curl_lines if "--interface phy1-sta0" in line)
    assert "-w '%{http_code} %{time_total}'" in curl
    assert "--max-time 3" in curl
    assert "http://example.com/health" in curl
    assert any("--interface wcl0" in line for line in curl_lines)


def test_build_batch_command_quotes_shell_metacharacters():
    hostile_iface = "phy1;touch /tmp/pwn"
    hostile_addr = "1.1.1.1; touch /tmp/pwn"
    targets = ProbeTargets(dns="dns.example; id", http_url="http://x/'; id '")
    cmd = build_batch_command(targets, [(hostile_iface, hostile_addr)])
    q_iface = shlex.quote(hostile_iface)
    q_addr = shlex.quote(hostile_addr)

    assert f"echo {shlex.quote('@@' + hostile_iface)}" in cmd
    assert f"iw dev {q_iface} station dump" in cmd
    assert f"ping -I {q_iface} -c 1 -W 1 {q_addr}" in cmd
    assert f"nslookup {shlex.quote('dns.example; id')}" in cmd
    assert f"--interface {q_iface}" in cmd
    assert shlex.quote("http://x/'; id '") in cmd
    # The dangerous fragments only ever appear inside their shell quotes.
    assert "ping -I phy1;" not in cmd
    assert "nslookup dns.example;" not in cmd


def test_build_batch_command_omits_optional_dns_and_http():
    targets = ProbeTargets(dns="", http_url="")
    cmd = build_batch_command(targets, [("wcl0", "10.0.0.1")])
    assert "nslookup" not in cmd
    assert "curl" not in cmd
    assert "echo '#DNS'" not in cmd
    assert "echo '#HTTP'" not in cmd
    assert "ping -I wcl0 -c 1 -W 1 10.0.0.1" in cmd
    assert "cat /proc/net/dev" in cmd


def test_probe_targets_default_dns_is_domain_resolved_without_server_arg():
    targets = ProbeTargets()
    # dns is the domain name to resolve, not a DNS server address.
    assert targets.dns == "www.baidu.com"
    assert not targets.dns.replace(".", "").isdigit()
    assert targets.dut == "" and targets.wan == "223.5.5.5" and targets.http_url == ""

    cmd = build_batch_command(targets, [("wcl0", "10.0.0.1")])
    dns_lines = [line for line in cmd.splitlines() if line.startswith("nslookup ")]
    assert len(dns_lines) == 1
    # Exactly one operand (the domain): no second host/DNS-server argument.
    args = [tok for tok in shlex.split(dns_lines[0]) if not tok.startswith((">", "2>"))]
    assert args == ["nslookup", "www.baidu.com"]


def test_parse_batch_output_attributes_each_layer():
    result = parse_batch_output(_batch_output())
    assert set(result) == {"phy1-sta0", "wcl0"}

    wireless = result["phy1-sta0"]
    assert set(wireless) == set(PROBE_KEYS)
    assert wireless["ping_dut_rtt"] == pytest.approx(2.345)
    assert wireless["ping_dut_loss"] == 0.0
    assert wireless["ping_wan_rtt"] is None
    assert wireless["ping_wan_loss"] == 1.0
    assert wireless["dns_ok"] is True
    assert wireless["dns_ms"] == pytest.approx(12.0)
    assert wireless["http_code"] == 200
    assert wireless["http_ms"] == pytest.approx(123.456)

    wired = result["wcl0"]
    assert wired["ping_dut_rtt"] == pytest.approx(1.0)
    assert wired["ping_dut_loss"] == 0.0
    assert wired["ping_wan_loss"] == 1.0
    # No DNS/HTTP sections for this iface -> None, not False/0.
    assert wired["dns_ok"] is None
    assert wired["dns_ms"] is None
    assert wired["http_code"] is None
    assert wired["http_ms"] is None

    assert parse_batch_output("") == {}


def test_parse_batch_output_marks_failed_dns_and_http():
    text = "\n".join(
        [
            "@@wcl0",
            "#DUT",
            "",
            "#WAN",
            "",
            "#DNS",
            "DNS 1 2005",
            "#HTTP",
            "000 3.001",
            "##NETDEV",
            "",
        ]
    )
    row = parse_batch_output(text)["wcl0"]
    assert row["ping_dut_rtt"] is None and row["ping_dut_loss"] is None
    assert row["ping_wan_rtt"] is None and row["ping_wan_loss"] is None
    assert row["dns_ok"] is False
    assert row["dns_ms"] == pytest.approx(2005.0)
    assert row["http_code"] is None
    assert row["http_ms"] == pytest.approx(3001.0)


def test_probe_device_merges_batch_sections_and_netdev(monkeypatch):
    calls: list[dict] = []

    def fake_ssh(host, username, cmd, timeout=15):
        calls.append({"host": host, "username": username, "cmd": cmd, "timeout": timeout})
        return SimpleNamespace(stdout=_batch_output(), stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    targets = ProbeTargets()
    clients = [("phy1-sta0", "aa:bb:cc:dd:ee:ff"), ("wcl0", "192.168.1.1")]
    result = probes.probe_device("192.168.1.1", "root", clients, targets)

    assert len(calls) == 1
    assert calls[0]["host"] == "192.168.1.1"
    assert calls[0]["username"] == "root"
    assert calls[0]["cmd"] == build_batch_command(targets, clients)
    assert calls[0]["timeout"] >= 15

    wireless = result["phy1-sta0"]
    assert wireless["ping_dut_rtt"] == pytest.approx(2.345)
    assert wireless["ping_wan_loss"] == 1.0
    assert wireless["tx_rate"] == pytest.approx(866.7)
    assert wireless["rx_rate"] == pytest.approx(433.3)
    assert wireless["rssi"] == -52
    assert wireless["rx_bytes"] == 5000
    assert wireless["tx_bytes"] == 7000

    wired = result["wcl0"]
    assert wired["ping_dut_rtt"] == pytest.approx(1.0)
    assert wired["tx_rate"] is None
    assert wired["rx_rate"] is None
    assert wired["rssi"] is None
    assert wired["rx_bytes"] == 8000
    assert wired["tx_bytes"] == 9000
    assert set(result) == {"phy1-sta0", "wcl0"}


def test_probe_device_returns_empty_dict_on_any_failure(monkeypatch):
    def boom(*args, **kwargs):
        raise TimeoutError("ssh timed out")

    monkeypatch.setattr(probes, "ssh_exec", boom)
    assert probes.probe_device("h", "u", [("wcl0", "10.0.0.1")], ProbeTargets()) == {}

    def failed(*args, **kwargs):
        return SimpleNamespace(stdout="", stderr="ssh: connect refused", returncode=255)

    monkeypatch.setattr(probes, "ssh_exec", failed)
    assert probes.probe_device("h", "u", [("wcl0", "10.0.0.1")], ProbeTargets()) == {}


# ---------------------------------------------------------------------------
# monitor.py — MonitorStore
# ---------------------------------------------------------------------------


def test_sample_columns_match_contract():
    assert SAMPLE_COLUMNS == (
        "ts",
        "device_id",
        "device_host",
        "device_name",
        "client_type",
        "index",
        "iface",
        "mac",
        "state",
        "tx_rate",
        "rx_rate",
        "rssi",
        "ip",
        "ping_dut_rtt",
        "ping_dut_loss",
        "ping_wan_rtt",
        "ping_wan_loss",
        "dns_ok",
        "dns_ms",
        "http_code",
        "http_ms",
        "rx_bps",
        "tx_bps",
        "rx_bytes",
        "tx_bytes",
    )


def test_insert_query_and_scope_filter(store):
    store.insert(
        [
            _sample(ts=20.0, device_id="a", rx_bps=3.0),
            _sample(
                ts=10.0,
                device_id="b",
                client_type="wired",
                iface="wcl0",
                rx_bps=2.0,
                dns_ok=True,
            ),
            _sample(ts=30.0, device_id="a", index=1, iface="phy1-sta1", rx_bps=1.0),
        ]
    )

    rows = store.query(["a"], 0.0, 1e12)
    assert [r["ts"] for r in rows] == [20.0, 30.0]
    assert [r["index"] for r in rows] == [0, 1]
    assert all(r["device_id"] == "a" for r in rows)
    assert all(set(r) == set(SAMPLE_COLUMNS) for r in rows)

    everything = store.query(["a", "b"], 0.0, 1e12)
    assert [r["ts"] for r in everything] == [10.0, 20.0, 30.0]

    # Time range is inclusive on both ends; empty device list means no rows.
    assert [r["ts"] for r in store.query(["a"], 20.0, 30.0)] == [20.0, 30.0]
    assert [r["ts"] for r in store.query(["a"], 20.0, 29.0)] == [20.0]
    assert store.query([], 0.0, 1e12) == []

    # dns_ok round-trips as a bool (not SQLite's 1).
    wired = store.query(["b"], 0.0, 1e12)[0]
    assert wired["dns_ok"] is True
    assert wired["client_type"] == "wired" and wired["iface"] == "wcl0"


def test_query_bucket_aggregates(store):
    base = 600_000.0  # minute-aligned
    rows = [
        _sample(
            ts=base + i * 5.0,
            rx_bps=10.0 * (i + 1),
            tx_bps=2.0 * (i + 1),
            rx_bytes=1000 + i * 100,
            tx_bytes=2000 + i * 100,
            rssi=-52,
            ping_wan_loss=1.0 if i % 2 else 0.0,
        )
        for i in range(12)
    ]
    store.insert(rows)

    raw = store.query(["a"], base, base + 60.0, bucket_s=5)
    assert len(raw) == 12

    bucketed = store.query(["a"], base, base + 60.0, bucket_s=60)
    assert len(bucketed) == 1
    row = bucketed[0]
    assert row["ts"] == base
    assert row["device_id"] == "a"
    assert row["client_type"] == "wireless"
    assert row["index"] == 0
    assert row["rx_bps"] == pytest.approx(65.0)  # mean of 10..120
    assert row["tx_bps"] == pytest.approx(13.0)  # mean of 2..24
    assert row["rx_bytes"] == 2100  # last (max) cumulative counter
    assert row["tx_bytes"] == 3100
    assert row["rssi"] == -52
    assert row["ping_wan_loss"] == pytest.approx(0.5)  # six of twelve points lost
    assert row["state"] == "online"


def test_prune_rolls_raw_to_1m_and_drops_old(tmp_path, store):
    now = 2_000_000_040.0  # minute-aligned
    cutoff = now - 7 * DAY_S
    old_base = cutoff - 120.0
    ancient = now - 31 * DAY_S
    recent = now - 10.0

    old_rows = [
        _sample(
            ts=old_base + i * 5.0,
            rx_bps=10.0 * (i + 1),
            tx_bps=2.0 * (i + 1),
            rx_bytes=1000 + i * 100,
            tx_bytes=2000 + i * 100,
        )
        for i in range(12)
    ]
    store.insert(old_rows)
    store.insert([_sample(ts=recent, rx_bps=7.0, rx_bytes=9999)])
    store.insert([_sample(ts=ancient + 5.0, index=9, iface="phy1-sta9", rx_bytes=10)])

    # Simulate raw rows awaiting a first rollup: the 1m table is only fed by
    # insert-maintenance or prune; drop it so prune must do the aggregation.
    conn = sqlite3.connect(tmp_path / "monitor.sqlite")
    try:
        conn.execute("DELETE FROM samples_1m")
        conn.commit()
    finally:
        conn.close()

    result = store.prune(now)
    assert result == {"raw_deleted": 13}  # 12 old + 1 ancient; recent stays

    remaining = store.query(["a"], 0.0, 1e12, bucket_s=5)
    assert [r["ts"] for r in remaining] == [recent]

    buckets = store.query(["a"], 0.0, 1e12, bucket_s=60)
    assert [r["ts"] for r in buckets] == [old_base]
    agg = buckets[0]
    assert agg["rx_bps"] == pytest.approx(65.0)
    assert agg["tx_bps"] == pytest.approx(13.0)
    assert agg["rx_bytes"] == 2100
    assert agg["tx_bytes"] == 3100
    assert agg["state"] == "online"
    # The 31-day-old bucket is gone (30-day retention on samples_1m).
    assert all(r["ts"] >= now - 30 * DAY_S for r in buckets)

    # Idempotent: nothing left to delete or duplicate.
    assert store.prune(now) == {"raw_deleted": 0}
    again = store.query(["a"], 0.0, 1e12, bucket_s=60)
    assert [r["ts"] for r in again] == [old_base]


def test_meta_roundtrip(tmp_path, store):
    assert store.get_meta("monitor_config") == ""
    assert store.get_meta("monitor_config", "{}") == "{}"
    store.set_meta("monitor_config", '{"interval_s": 5.0}')
    assert store.get_meta("monitor_config") == '{"interval_s": 5.0}'
    store.set_meta("monitor_config", '{"interval_s": 10.0}')
    assert store.get_meta("monitor_config") == '{"interval_s": 10.0}'

    reopened = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        assert reopened.get_meta("monitor_config") == '{"interval_s": 10.0}'
    finally:
        reopened.close()


# ---------------------------------------------------------------------------
# monitor.py — MonitorSampler
# ---------------------------------------------------------------------------


def test_sampler_builds_rows_and_publishes(store):
    events = _RecordingBus()
    session = _FakeSession(
        "dev-a",
        host="192.168.1.1",
        username="root",
        vif_statuses=[_vif_status(0)],
        wired_statuses=[_wired_status(0)],
        netdevs={0: "phy1-sta0"},
    )
    fleet = _FakeFleet(
        events,
        {"dev-a": session},
        records={"dev-a": _FakeRecord("dev-a", "192.168.1.1", "Lab A")},
        scope_ids=["dev-a"],
    )
    probe_calls: list[tuple] = []

    def fake_probe(host, username, clients, targets):
        probe_calls.append((host, username, list(clients), targets))
        return {
            "phy1-sta0": _probe_payload(),
            "wcl0": _probe_payload(
                tx_rate=None,
                rx_rate=None,
                rssi=None,
                ping_wan_rtt=30.0,
                ping_wan_loss=0.0,
                rx_bytes=8000,
                tx_bytes=9000,
            ),
        }

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    now = 1_700_000_000.0
    rows = sampler.sample_once(now)

    assert len(rows) == 2
    by_key = {(r["client_type"], r["index"]): r for r in rows}
    wireless = by_key[("wireless", 0)]
    wired = by_key[("wired", 0)]

    assert wireless["ts"] == now
    assert wireless["device_id"] == "dev-a"
    assert wireless["device_host"] == "192.168.1.1"
    assert wireless["device_name"] == "Lab A"
    assert wireless["iface"] == "phy1-sta0"
    assert wireless["ip"] == "10.0.0.2"
    assert wireless["mac"] == "02:00:00:00:00:01"
    assert wireless["state"] == "online"
    assert wireless["tx_rate"] == 866.7 and wireless["rx_rate"] == 433.3
    assert wireless["rssi"] == -52
    assert wireless["ping_dut_rtt"] == 1.5 and wireless["ping_dut_loss"] == 0.0
    assert wireless["ping_wan_rtt"] is None and wireless["ping_wan_loss"] == 1.0
    assert wireless["dns_ok"] is True and wireless["dns_ms"] == 12.0
    assert wireless["http_code"] == 200 and wireless["http_ms"] == 23.0
    assert wireless["rx_bytes"] == 5000 and wireless["tx_bytes"] == 7000
    # First observation has no previous byte counter -> no rate yet.
    assert wireless["rx_bps"] is None and wireless["tx_bps"] is None

    # A total WAN loss must never rewrite the cached client state to offline.
    assert wireless["ping_wan_loss"] == 1.0
    assert wireless["state"] == "online"
    assert set(wireless) == set(SAMPLE_COLUMNS)

    assert wired["iface"] == "wcl0"
    assert wired["client_type"] == "wired"
    assert wired["ip"] == "10.0.1.2" and wired["mac"] == "02:00:00:00:00:02"
    assert wired["state"] == "online"
    assert wired["tx_rate"] is None and wired["rx_rate"] is None and wired["rssi"] is None
    assert wired["ping_wan_rtt"] == 30.0 and wired["ping_wan_loss"] == 0.0
    assert wired["device_name"] == "Lab A"
    assert wired["rx_bytes"] == 8000 and wired["tx_bytes"] == 9000

    # Probe inputs: wireless DUT defaults to the client's BSSID, wired to the host.
    assert len(probe_calls) == 1
    host, username, clients, targets = probe_calls[0]
    assert host == "192.168.1.1" and username == "root"
    assert clients == [("phy1-sta0", "aa:bb:cc:dd:ee:ff"), ("wcl0", "192.168.1.1")]
    assert targets == sampler.targets == ProbeTargets()

    # SSE: one monitor event per device, tagged with device_id, after the write.
    monitor_events = [ev for ev in events.published if ev["type"] == "monitor"]
    assert len(monitor_events) == 1
    assert monitor_events[0] == {"type": "monitor", "device_id": "dev-a", "rows": rows}

    stored = store.query(["dev-a"], 0.0, 1e12)
    assert len(stored) == 2
    assert {r["client_type"] for r in stored} == {"wireless", "wired"}


def test_sampler_probe_exception_does_not_kill(store):
    events = _RecordingBus()
    session = _FakeSession(
        "dev-a",
        vif_statuses=[_vif_status(0)],
        wired_statuses=[_wired_status(0)],
        netdevs={0: "phy1-sta0"},
    )
    fleet = _FakeFleet(
        events,
        {"dev-a": session},
        records={"dev-a": _FakeRecord("dev-a", "192.168.1.1", "Lab A")},
    )

    def boom(*args, **kwargs):
        raise RuntimeError("ssh exploded")

    sampler = MonitorSampler(fleet, store, probe_fn=boom)
    rows = sampler.sample_once(1_700_000_000.0)

    assert len(rows) == 2
    for row in rows:
        assert row["state"] == "online"
        for key in PROBE_KEYS + (
            "tx_rate",
            "rx_rate",
            "rssi",
            "rx_bytes",
            "tx_bytes",
            "rx_bps",
            "tx_bps",
        ):
            assert row[key] is None, key

    stored = store.query(["dev-a"], 0.0, 1e12)
    assert len(stored) == 2
    assert all(r["state"] == "online" and r["ping_wan_loss"] is None for r in stored)
    assert [ev["type"] for ev in events.published] == ["monitor"]


def test_sampler_scope_and_connected_filter(store):
    events = _RecordingBus()
    connected_a = _FakeSession(
        "a", host="10.0.0.1", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"}
    )
    connected_b = _FakeSession(
        "b", host="10.0.0.2", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"}
    )
    offline_c = _FakeSession(
        "c",
        host="10.0.0.3",
        connected=False,
        vif_statuses=[_vif_status(0)],
        netdevs={0: "phy1-sta0"},
    )
    fleet = _FakeFleet(
        events,
        {"a": connected_a, "b": connected_b, "c": offline_c},
        records={
            "a": _FakeRecord("a", "10.0.0.1", "A"),
            "b": _FakeRecord("b", "10.0.0.2", "B"),
            "c": _FakeRecord("c", "10.0.0.3", "C"),
        },
        scope_ids=["a", "c"],
    )
    probed: list[str] = []

    def fake_probe(host, username, clients, targets):
        probed.append(host)
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    rows = sampler.sample_once(100.0)

    # b is connected but outside the scope; c is in scope but disconnected.
    assert {r["device_id"] for r in rows} == {"a"}
    assert probed == ["10.0.0.1"]
    assert store.query(["b", "c"], 0.0, 1e12) == []


def test_sampler_keeps_cached_state_without_netdev_and_skips_probe(store):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(2, state="disconnect", ip="")],
        netdevs={},  # VIF row exists in the cached view but has no netdev yet
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    probed: list = []

    def fake_probe(*args, **kwargs):
        probed.append(args)
        return {}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    rows = sampler.sample_once(100.0)

    assert probed == []  # no ping-able interface -> no SSH call
    assert len(rows) == 1
    row = rows[0]
    assert row["iface"] == "" and row["client_type"] == "wireless" and row["index"] == 2
    assert row["state"] == "disconnect"
    assert row["ip"] == ""
    assert row["ping_wan_loss"] is None and row["rx_bps"] is None
    assert len(store.query(["a"], 0.0, 1e12)) == 1


def test_sampler_uses_configured_dut_override(store):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(0)],
        wired_statuses=[_wired_status(0)],
        netdevs={0: "phy1-sta0"},
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    seen: list[list[tuple[str, str]]] = []

    def fake_probe(host, username, clients, targets):
        seen.append(list(clients))
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    sampler.targets = ProbeTargets(dut="10.0.0.254", wan="1.1.1.1", dns="", http_url="")
    rows = sampler.sample_once(100.0)

    assert len(rows) == 2
    assert seen == [[("phy1-sta0", "10.0.0.254"), ("wcl0", "10.0.0.254")]]


def test_sampler_bandwidth_uses_netdev_delta(store):
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    payloads = iter(
        [
            {"rx_bytes": 5000, "tx_bytes": 4000},
            {"rx_bytes": 6000, "tx_bytes": 5000},
            {"rx_bytes": 6000, "tx_bytes": 5000},
            {"rx_bytes": 100, "tx_bytes": 200},  # counter reset (iface recreated)
            {"rx_bytes": 600, "tx_bytes": 700},
        ]
    )

    def fake_probe(host, username, clients, targets):
        return {"phy1-sta0": _probe_payload(**next(payloads))}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)

    first = sampler.sample_once(1000.0)[0]
    assert (first["rx_bps"], first["tx_bps"]) == (None, None)
    assert (first["rx_bytes"], first["tx_bytes"]) == (5000, 4000)

    second = sampler.sample_once(1005.0)[0]
    assert second["rx_bps"] == pytest.approx(200.0)  # (6000-5000)/5s
    assert second["tx_bps"] == pytest.approx(200.0)
    assert (second["rx_bytes"], second["tx_bytes"]) == (6000, 5000)

    third = sampler.sample_once(1010.0)[0]
    assert third["rx_bps"] == pytest.approx(0.0)
    assert third["tx_bps"] == pytest.approx(0.0)

    reset = sampler.sample_once(1015.0)[0]
    assert (reset["rx_bps"], reset["tx_bps"]) == (None, None)
    assert reset["rx_bytes"] == 100

    after_reset = sampler.sample_once(1020.0)[0]
    assert after_reset["rx_bps"] == pytest.approx(100.0)
    assert after_reset["tx_bps"] == pytest.approx(100.0)


def test_sampler_keeps_byte_baseline_across_failed_probe(store):
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    responses = iter(
        [
            {"rx_bytes": 1000, "tx_bytes": 2000},
            RuntimeError("probe timeout"),
            {"rx_bytes": 1500, "tx_bytes": 2500},
        ]
    )

    def fake_probe(host, username, clients, targets):
        nxt = next(responses)
        if isinstance(nxt, Exception):
            raise nxt
        return {"phy1-sta0": _probe_payload(**nxt)}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    first = sampler.sample_once(100.0)[0]
    assert first["rx_bps"] is None

    missing = sampler.sample_once(105.0)[0]
    assert missing["rx_bytes"] is None and missing["rx_bps"] is None
    assert missing["state"] == "online"

    recovered = sampler.sample_once(110.0)[0]
    assert recovered["rx_bps"] == pytest.approx(50.0)  # (1500-1000)/10s
    assert recovered["tx_bps"] == pytest.approx(50.0)


def test_sampler_default_probe_uses_ssh_batch(store, monkeypatch):
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    captured: dict = {}

    def fake_ssh(host, username, cmd, timeout=15):
        captured.update(host=host, username=username, cmd=cmd, timeout=timeout)
        return SimpleNamespace(stdout=_batch_output(), stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    sampler = MonitorSampler(fleet, store)  # default probe_fn == probes.probe_device
    rows = sampler.sample_once(1000.0)

    assert len(rows) == 1
    row = rows[0]
    assert captured["host"] == "192.168.1.1" and captured["username"] == "root"
    assert "-I phy1-sta0 -c 1 -W 1 aa:bb:cc:dd:ee:ff" in captured["cmd"]
    # The default config resolves a real domain through the router's resolver.
    assert "nslookup www.baidu.com >/dev/null 2>&1" in captured["cmd"].splitlines()
    assert row["ping_dut_rtt"] == pytest.approx(2.345)
    assert row["ping_wan_loss"] == 1.0
    assert row["rssi"] == -52 and row["tx_rate"] == pytest.approx(866.7)
    assert row["rx_bytes"] == 5000 and row["tx_bytes"] == 7000
    assert row["state"] == "online"


def test_sampler_does_not_publish_when_store_insert_fails(store, monkeypatch):
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )

    def fake_probe(host, username, clients, targets):
        return {"phy1-sta0": _probe_payload()}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)

    def disk_full(rows):
        raise RuntimeError("disk full")

    monkeypatch.setattr(store, "insert", disk_full)
    with pytest.raises(RuntimeError, match="disk full"):
        sampler.sample_once(1000.0)
    # "Write, then publish": a failed write must not leak a monitor event.
    assert [ev for ev in events.published if ev["type"] == "monitor"] == []


def test_sampler_run_survives_errors_and_stop_wakes(store):
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    calls: list[float] = []
    lock = threading.Lock()

    def boom(*args, **kwargs):
        with lock:
            calls.append(time.monotonic())
        raise RuntimeError("probe down")

    sampler = MonitorSampler(fleet, store, interval_s=0.02, probe_fn=boom)
    sampler.start()
    try:
        deadline = time.monotonic() + 3.0
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(calls) >= 2, "sampler thread died after a failing round"
        assert sampler.is_alive()
    finally:
        sampler.stop()
        sampler.join(timeout=2.0)
    assert not sampler.is_alive()
    # Failing probe rounds still persisted rows with None probe fields.
    assert len(store.query(["a"], 0.0, 1e12)) >= 1
