"""Monitor sampling tests: probe parsing, SQLite store and the sampler thread.

The first nine cases are the plan's Task 4 smoke tests; the rest pin the
interfaces and invariants from the brief (batch-command quoting, per-interface
attribution, probe failure -> None fields, scope/connected filtering, netdev
byte deltas, prune idempotency, meta persistence and the never-crash run loop).
"""

from __future__ import annotations

import logging
import re
import shlex
import sqlite3
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

import bpi_vif_manager.webapp.monitor as monitor_module
from bpi_vif_manager.webapp import probes
from bpi_vif_manager.webapp.events import EventBus
from bpi_vif_manager.webapp.monitor import (
    SAMPLE_COLUMNS,
    SAMPLER_MAX_WORKERS,
    MonitorSampler,
    MonitorStore,
)
from bpi_vif_manager.webapp.probes import (
    ProbeTargets,
    build_batch_command,
    parse_batch_output,
    parse_netdev,
    parse_ping,
    parse_station_dump,
)
from bpi_vif_manager.webapp.report_model import ClientIdentity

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
    def __init__(
        self, netdevs: dict[int, str], bindings: dict[int, dict] | None = None
    ) -> None:
        self.netdevs = dict(netdevs)
        self.bindings = {int(k): dict(v) for k, v in (bindings or {}).items()}
        self.vif_bindings_calls = 0

    def get_vif_netdevs(self) -> dict[int, str]:
        return dict(self.netdevs)

    def get_vif_bindings(self) -> dict[int, dict]:
        self.vif_bindings_calls += 1
        return {k: dict(v) for k, v in self.bindings.items()}


class _FakeWiredManager:
    def __init__(self, bindings: dict[int, dict] | None = None) -> None:
        self.bindings = {int(k): dict(v) for k, v in (bindings or {}).items()}
        self.client_bindings_calls = 0

    def get_client_bindings(self) -> dict[int, dict]:
        self.client_bindings_calls += 1
        return {k: dict(v) for k, v in self.bindings.items()}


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
        vif_bindings: dict[int, dict] | None = None,
        wired_bindings: dict[int, dict] | None = None,
    ) -> None:
        self.device_id = device_id
        self.host = host
        self.username = username
        self.manager = (
            _FakeVifManager(netdevs or {}, vif_bindings) if connected else None
        )
        self.wired_manager = _FakeWiredManager(wired_bindings) if connected else None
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


def _netdev_text(phy: tuple[int, int] = (5000, 7000), wcl: tuple[int, int] = (8000, 9000)) -> str:
    return (
        "Inter-|   Receive                                                |  Transmit\n"
        " face |bytes    packets errs drop fifo frame compressed multicast"
        "|bytes    packets errs drop fifo colls carrier compressed\n"
        f"phy1-sta0: {phy[0]} 50 0 0 0 0 0 0 {phy[1]} 70 0 0 0 0 0 0\n"
        f"  wcl0: {wcl[0]} 80 0 0 0 0 0 0 {wcl[1]} 90 0 0 0 0 0 0\n"
        "  eth0: 1000 10 0 0 0 0 0 0 2000 20 0 0 0 0 0 0\n"
    )


_NETDEV_TEXT = _netdev_text()


def _batch_output() -> str:
    """Hand-written stdout fixture for phy1-sta0 + wcl0 (all probes, http included)."""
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
        "#END",
        "@@wcl0",
        "#DUT",
        _ping_ok("1.0"),
        "#WAN",
        _ping_loss(),
        "#END",
        "##NETDEV",
        _NETDEV_TEXT,
    ]
    return "\n".join(parts)


def _run_generated_script(
    cmd: str,
    *,
    without_ipv4: tuple[str, ...] = (),
    stations: dict[str, str] | None = None,
    pings: dict[tuple[str, str], str] | None = None,
    dns_results: dict[str, tuple[int, int]] | None = None,
    http_results: dict[str, tuple[str, float]] | None = None,
    netdev: str = "",
) -> str:
    """Emulate the router shell for ``build_batch_command``'s script grammar.

    This derives stdout from the **real generated script** with stub binaries
    instead of a hand-written fixture, and frames it exactly like the remote
    shell: ``echo``, ``ping``, ``iw``, ``cat`` end their lines with a newline,
    while ``curl`` writes *exactly* its ``-w`` format (which only ends the line
    because the script's format contains ``\\n``). Each client's subshell
    writes a separate file and adds a trailer. Stub probes complete immediately,
    so the collector emits each completed section on its first pass.
    """
    stations = stations or {}
    pings = pings or {}
    dns_results = dns_results or {}
    http_results = http_results or {}
    out: list[str] = []
    finished: list[str] = []
    current: list[str] | None = None
    env: dict[str, str] = {}
    pending_dns: tuple[int, int] = (1, 0)

    def emit(text: str) -> None:
        (current if current is not None else out).append(text)

    exited = False
    collecting = False
    for line in cmd.splitlines():
        if line == "echo '##NETDEV'":
            collecting = False
        if collecting:
            continue
        if line.startswith(("probe_dir=", "trap ")):
            continue
        if exited and not line.startswith(") > "):
            continue
        if line == "(":
            assert current is None, "nested subshell"
            current = []
            env = {}
            pending_dns = (1, 0)
            continue
        if line.startswith(") > "):
            close = re.fullmatch(r'\) > "\$probe_dir/\d+"\.part 2>/dev/null &', line)
            assert close, f"unhandled subshell close: {line!r}"
            assert current is not None
            finished.append("".join(current) + "#END\n")
            current = None
            exited = False
            continue
        if line.startswith("pending="):
            out.extend(finished)
            collecting = True
            continue
        if line.startswith("echo "):
            arg = line[len("echo ") :]
            if arg.startswith("'") and arg.endswith("'"):
                text = arg[1:-1]
            elif arg.startswith('"') and arg.endswith('"'):
                # The only double-quoted echo is the DNS result; expand its vars.
                arith = re.fullmatch(r"DNS \$(\w+) \$\(\( \((\w+) - (\w+)\) \* 10 \)\)", arg[1:-1])
                assert arith, f"unhandled echo line: {line!r}"
                rc_var, t1_var, t0_var = arith.groups()
                elapsed = (int(env[t1_var]) - int(env[t0_var])) * 10
                text = f"DNS {env[rc_var]} {elapsed}"
            else:
                text = arg
            emit(text + "\n")
        elif line.startswith("iw dev "):
            iface = shlex.split(line)[2]
            emit(stations.get(iface, ""))
        elif line.startswith("ip -4 addr show dev "):
            assert line.endswith(" 2>/dev/null | grep -q 'inet ' || exit 0")
            exited = shlex.split(line)[5] in without_ipv4
        elif line.startswith("ping "):
            tokens = shlex.split(line)
            iface = tokens[tokens.index("-I") + 1]
            addr = [tok for tok in tokens if not tok.startswith("2>")][-1]
            emit(pings.get((iface, addr), ""))
        elif line.startswith("_dns_t0="):
            env["_dns_t0"] = "1000"
        elif line.startswith("nslookup "):
            tokens = [tok for tok in shlex.split(line) if not tok.startswith((">", "2>", "&"))]
            assert tokens[0] == "nslookup" and len(tokens) == 2, line
            rc, elapsed_ms = dns_results.get(tokens[1], (1, 0))
            env["_dns_rc"] = str(rc)
            pending_dns = (rc, elapsed_ms)
        elif line in ("_dns_pid=$!", "_dns_wd=$!"):
            pass
        elif line.startswith("( sleep "):
            pass  # watchdog subshell: the fake nslookup already finished
        elif line == "wait $_dns_pid 2>/dev/null":
            pass  # the emulated result is ready immediately
        elif line == "kill $_dns_wd 2>/dev/null":
            pass
        elif line == "_dns_rc=$?":
            env["_dns_rc"] = str(pending_dns[0])
        elif line.startswith("_dns_t1="):
            env["_dns_t1"] = str(int(env["_dns_t0"]) + pending_dns[1] // 10)
        elif line.startswith("curl "):
            tokens = shlex.split(line)
            fmt = tokens[tokens.index("-w") + 1]
            iface = tokens[tokens.index("--interface") + 1]
            code, seconds = http_results.get(iface, ("000", 0.0))
            rendered = fmt.replace("%{http_code}", code).replace("%{time_total}", f"{seconds:.6f}")
            # curl -w interprets backslash escapes and adds no newline of its own.
            emit(rendered.replace("\\n", "\n").replace("\\t", "\t"))
        elif line == "cat /proc/net/dev":
            emit(netdev)
        else:
            raise AssertionError(f"unhandled script line: {line!r}")
    assert current is None, "unterminated subshell"
    return "".join(out)


def _stub_stdout(
    cmd: str,
    *,
    wan: str = "8.8.8.8",
    netdev: str | None = None,
    http_results: dict[str, tuple[str, float]] | None = None,
    dns_results: dict[str, tuple[int, int]] | None = None,
) -> str:
    """Run ``cmd`` for the standard two-client fleet: phy1-sta0 + wcl0."""
    return _run_generated_script(
        cmd,
        stations={"phy1-sta0": _station_dump()},
        pings={
            ("phy1-sta0", "10.0.0.1"): _ping_ok("2.345"),
            ("phy1-sta0", wan): _ping_loss(),
            ("wcl0", "10.0.1.1"): _ping_ok("1.0"),
            ("wcl0", wan): _ping_loss(),
        },
        dns_results=dns_results if dns_results is not None else {"www.baidu.com": (0, 20)},
        http_results=http_results
        if http_results is not None
        else {"phy1-sta0": ("200", 0.123456), "wcl0": ("204", 0.05)},
        netdev=_NETDEV_TEXT if netdev is None else netdev,
    )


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
    clients = [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.100")]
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
    assert "ping -I phy1-sta0 -c 1 -W 1 10.0.0.1 2>/dev/null" in lines
    assert "ping -I phy1-sta0 -c 1 -W 1 8.8.8.8 2>/dev/null" in lines
    assert "ping -I wcl0 -c 1 -W 1 10.0.1.100 2>/dev/null" in lines
    # One bounded DNS lookup per client iface, the domain resolved by the default resolver.
    dns_lines = [line for line in lines if "nslookup " in line]
    assert dns_lines == ["nslookup example.com >/dev/null 2>&1 &"] * 2
    # The bound is shell-level (BusyBox here has no `timeout` applet): a
    # background nslookup is waited on while a watchdog kills it after the bound.
    assert f"( sleep {probes.DNS_TIMEOUT_S}; kill $_dns_pid 2>/dev/null ) &" in lines
    assert "wait $_dns_pid 2>/dev/null" in lines

    # One HTTP probe per client interface, bound to that interface. The -w
    # format ends with \n: curl does not append a newline by itself, so without
    # it the next marker would be glued onto the HTTP result line.
    curl_lines = [line for line in lines if line.startswith("curl ")]
    assert len(curl_lines) == 2
    curl = next(line for line in curl_lines if "--interface phy1-sta0" in line)
    assert "-w '%{http_code} %{time_total}\\n'" in curl
    assert "--max-time 3" in curl
    assert "http://example.com/health" in curl
    assert any("--interface wcl0" in line for line in curl_lines)


def test_build_batch_command_probes_clients_in_parallel_temp_files():
    """Each client runs in a background subshell before the bounded collector starts."""
    targets = ProbeTargets(wan="8.8.8.8", dns="", http_url="")
    clients = [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.1"), ("wcl1", "10.0.1.2")]
    lines = build_batch_command(targets, clients).splitlines()

    # One subshell per client, each writing its own /tmp file.
    assert lines.count("(") == 3
    collect_at = lines.index("pending='0 1 2'")
    for index in range(3):
        assert lines.index(f') > "$probe_dir/{index}".part 2>/dev/null &') < collect_at
    assert '        if [ -f "$probe_dir/$index" ]; then' in lines[collect_at:]
    assert '    [ "${uptime%%.*}" -lt "$deadline" ] || break' in lines[collect_at:]
    assert lines[-2] == "echo '##NETDEV'"
    assert lines[-1] == "cat /proc/net/dev"
    # Each ping stays bound to its own iface, and appears inside its subshell.
    pings = [line for line in lines if line.startswith("ping ")]
    assert pings == [
        "ping -I phy1-sta0 -c 1 -W 1 10.0.0.1 2>/dev/null",
        "ping -I phy1-sta0 -c 1 -W 1 8.8.8.8 2>/dev/null",
        "ping -I wcl0 -c 1 -W 1 10.0.1.1 2>/dev/null",
        "ping -I wcl0 -c 1 -W 1 8.8.8.8 2>/dev/null",
        "ping -I wcl1 -c 1 -W 1 10.0.1.2 2>/dev/null",
        "ping -I wcl1 -c 1 -W 1 8.8.8.8 2>/dev/null",
    ]
    # No client address is a MAC: the DUT target is always an IP/hostname.
    assert "aa:bb:cc:dd:ee:ff" not in build_batch_command(
        targets, [("phy1-sta0", "10.0.0.1")]
    )


def test_build_batch_command_without_dut_still_emits_wan_and_dns_sections():
    """A client with no resolvable gateway keeps WAN/DNS probes, only DUT is empty."""
    targets = ProbeTargets(wan="8.8.8.8", dns="example.com", http_url="")
    cmd = build_batch_command(targets, [("phy1-sta0", "")])
    lines = cmd.splitlines()
    assert "echo '#DUT'" in lines
    assert "echo '#WAN'" in lines
    assert "echo '#DNS'" in lines
    assert not any(line.startswith("ping -I phy1-sta0 -c 1 -W 1 2>/dev/null") for line in lines)
    assert "ping -I phy1-sta0 -c 1 -W 1 8.8.8.8 2>/dev/null" in lines
    parsed = parse_batch_output(
        _run_generated_script(
            cmd,
            pings={("phy1-sta0", "8.8.8.8"): _ping_loss()},
            dns_results={"example.com": (0, 20)},
        )
    )
    row = parsed["phy1-sta0"]
    assert row["ping_dut_rtt"] is None and row["ping_dut_loss"] is None
    assert row["ping_wan_loss"] == 1.0
    assert row["dns_ok"] is True and row["dns_ms"] == pytest.approx(20.0)


def test_dhcp_pending_keeps_station_but_skips_active_probes_for_only_that_client():
    cmd = build_batch_command(
        ProbeTargets(http_url="http://example.com"),
        [("phy1-sta0", "10.0.0.1"), ("phy1-sta1", "10.0.0.1")],
    )
    output = _run_generated_script(
        cmd,
        without_ipv4=("phy1-sta0",),
        stations={"phy1-sta0": _station_dump()},
        pings={
            ("phy1-sta0", "10.0.0.1"): _ping_loss(),
            ("phy1-sta0", "223.5.5.5"): _ping_loss(),
            ("phy1-sta1", "10.0.0.1"): _ping_ok(),
            ("phy1-sta1", "223.5.5.5"): _ping_loss(),
        },
        netdev=_NETDEV_TEXT,
    )
    rows = parse_batch_output(output)
    assert all(rows["phy1-sta0"][key] is None for key in PROBE_KEYS)
    assert _station_dump() in output and _NETDEV_TEXT in output
    assert rows["phy1-sta1"]["ping_dut_loss"] == 0.0
    assert rows["phy1-sta1"]["ping_wan_loss"] == 1.0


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
    assert f"nslookup {shlex.quote('dns.example; id')} >/dev/null 2>&1 &" in cmd
    assert f"--interface {q_iface}" in cmd
    assert shlex.quote("http://x/'; id '") in cmd
    # The dangerous fragments only ever appear inside their shell quotes.
    assert "ping -I phy1;" not in cmd
    assert "nslookup dns.example;" not in cmd


def test_build_batch_command_omits_optional_dns_and_http():
    targets = ProbeTargets(dns="", http_url="")
    cmd = build_batch_command(targets, [("wcl0", "10.0.0.1")])
    assert "nslookup" not in cmd
    assert "nslookup" not in cmd
    assert "_dns_wd=" not in cmd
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
    dns_lines = [line for line in cmd.splitlines() if "nslookup " in line]
    assert len(dns_lines) == 1
    # Exactly one operand (the domain): no second host/DNS-server argument.
    args = [tok for tok in shlex.split(dns_lines[0]) if not tok.startswith((">", "2>", "&"))]
    assert args == ["nslookup", "www.baidu.com"]


def test_build_batch_command_bounds_dns_lookup_with_timeout():
    # A stalled resolver must not run past the per-client budget that
    # probe_device's SSH timeout estimate assumes (DNS_TIMEOUT_S == 3 s).
    assert probes.DNS_TIMEOUT_S == 3
    assert probes.HTTP_TIMEOUT_S == 3
    targets = ProbeTargets(dns="stalled.example", http_url="http://example.com/health")
    cmd = build_batch_command(targets, [("wcl0", "10.0.0.1")])
    dns_lines = [line for line in cmd.splitlines() if "nslookup " in line]
    assert dns_lines == ["nslookup stalled.example >/dev/null 2>&1 &"]
    # A lookup still running after the bound is killed by the watchdog ->
    # wait returns non-zero -> dns_ok False.
    assert f"( sleep {probes.DNS_TIMEOUT_S}; kill $_dns_pid 2>/dev/null ) &" in cmd.splitlines()
    # Do not depend on an external `timeout` binary: the ImmortalWrt BusyBox
    # builds on the test routers do not have that applet.
    assert not any(line.startswith("timeout ") for line in cmd.splitlines())
    curl_line = next(line for line in cmd.splitlines() if line.startswith("curl "))
    assert f"--max-time {probes.HTTP_TIMEOUT_S}" in curl_line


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

    def fake_ssh(host, username, cmd, *, timeout, script):
        calls.append({"host": host, "username": username, "cmd": cmd, "script": script})
        return SimpleNamespace(stdout=_batch_output(), stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    targets = ProbeTargets()
    clients = [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.1")]
    result = probes.probe_device("192.168.1.1", "root", clients, targets)

    assert len(calls) == 1
    assert calls[0]["host"] == "192.168.1.1"
    assert calls[0]["username"] == "root"
    assert calls[0]["cmd"] == "sh -s"
    assert calls[0]["script"] == build_batch_command(targets, clients) + "\n"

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


def test_probe_device_keeps_completed_client_and_retries_missing_client(monkeypatch):
    from subprocess import TimeoutExpired

    first = f"@@phy1-sta0\n#DUT\n{_ping_ok()}#WAN\n{_ping_loss()}#END\n"
    second = f"@@wcl0\n#DUT\n{_ping_ok()}#WAN\n{_ping_ok()}#END\n##NETDEV\n{_NETDEV_TEXT}"
    calls = []

    def fake_ssh(host, username, cmd, **kwargs):
        calls.append(kwargs["script"])
        if len(calls) == 1:
            raise TimeoutExpired("ssh", 10, output=first.encode())
        return SimpleNamespace(stdout=second, stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    result = probes.probe_device(
        "h", "u", [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.1")], ProbeTargets()
    )

    assert result["phy1-sta0"]["ping_wan_loss"] == 1.0
    assert result["wcl0"]["ping_wan_loss"] == 0.0
    assert result["wcl0"]["rx_bytes"] == 8000
    assert len(calls) == 2
    assert "@@phy1-sta0" not in calls[1] and "@@wcl0" in calls[1]


def test_builder_parser_roundtrip_with_http_url_configured(monkeypatch):
    """Regression: curl -w output must end its line before the next marker.

    stdout is derived from the real generated script (stub binaries, real shell
    framing) with ``http_url`` configured. The HTTP result must not swallow the
    next ``@@iface`` / ``##NETDEV`` marker: every iface keeps its http fields
    and the netdev block still yields rx/tx bytes.
    """
    targets = ProbeTargets(wan="8.8.8.8", http_url="http://example.com/health")
    clients = [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.1")]
    script = build_batch_command(targets, clients)
    stdout = _stub_stdout(script)

    # Framing: the HTTP result owns its line, followed by the next marker.
    assert "200 0.123456\n#END\n@@wcl0\n" in stdout
    assert "204 0.050000\n#END\n##NETDEV\n" in stdout
    assert "##NETDEV" in stdout.splitlines()

    parsed = parse_batch_output(stdout)
    assert set(parsed) == {"phy1-sta0", "wcl0"}
    assert parsed["phy1-sta0"]["http_code"] == 200
    assert parsed["phy1-sta0"]["http_ms"] == pytest.approx(123.456)
    assert parsed["wcl0"]["http_code"] == 204
    assert parsed["wcl0"]["http_ms"] == pytest.approx(50.0)

    monkeypatch.setattr(
        probes,
        "ssh_exec",
        lambda *args, **kwargs: SimpleNamespace(stdout=stdout, stderr="", returncode=0),
    )
    result = probes.probe_device("192.168.1.1", "root", clients, targets)
    assert set(result) == {"phy1-sta0", "wcl0"}
    wireless = result["phy1-sta0"]
    wired = result["wcl0"]
    # HTTP parsed for every interface (previously None for all of them).
    assert wireless["http_code"] == 200 and wireless["http_ms"] == pytest.approx(123.456)
    assert wired["http_code"] == 204 and wired["http_ms"] == pytest.approx(50.0)
    # Sections stay separate: each iface keeps its own ping/DNS/station data.
    assert wireless["ping_dut_rtt"] == pytest.approx(2.345)
    assert wired["ping_dut_rtt"] == pytest.approx(1.0)
    assert wireless["ping_wan_loss"] == 1.0 and wired["ping_wan_loss"] == 1.0
    assert wireless["dns_ok"] is True and wireless["dns_ms"] == pytest.approx(20.0)
    assert wired["dns_ok"] is True and wired["dns_ms"] == pytest.approx(20.0)
    assert wireless["tx_rate"] == pytest.approx(866.7) and wireless["rssi"] == -52
    assert wired["tx_rate"] is None and wired["rssi"] is None
    # ##NETDEV was still found after the HTTP lines: bytes were not lost.
    assert (wireless["rx_bytes"], wireless["tx_bytes"]) == (5000, 7000)
    assert (wired["rx_bytes"], wired["tx_bytes"]) == (8000, 9000)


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
        vif_bindings={0: {"ip": "10.0.0.2", "gateway": "10.0.0.1"}},
        wired_bindings={0: {"ip": "10.0.1.2", "gateway": "10.0.1.1"}},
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

    # Probe inputs: both client types default the DUT to their own gateway
    # (never the AP's BSSID MAC).
    assert len(probe_calls) == 1
    host, username, clients, targets = probe_calls[0]
    assert host == "192.168.1.1" and username == "root"
    assert clients == [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.1")]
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


def test_sampler_invalidates_byte_baseline_across_failed_probe(store):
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
            {"rx_bytes": 1600, "tx_bytes": 2600},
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
    assert recovered["rx_bps"] is None and recovered["tx_bps"] is None
    resumed = sampler.sample_once(115.0)[0]
    assert resumed["rx_bps"] == pytest.approx(20.0)
    assert resumed["tx_bps"] == pytest.approx(20.0)


def test_sampler_default_probe_uses_ssh_batch(store, monkeypatch):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(0)],
        netdevs={0: "phy1-sta0"},
        vif_bindings={0: {"ip": "10.0.0.2", "gateway": "10.0.0.1"}},
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    captured: dict = {}

    def fake_ssh(host, username, cmd, *, timeout, script):
        captured.update(host=host, username=username, cmd=script, timeout=timeout)
        return SimpleNamespace(stdout=_batch_output(), stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    sampler = MonitorSampler(fleet, store)  # default probe_fn == probes.probe_device
    rows = sampler.sample_once(1000.0)

    assert len(rows) == 1
    row = rows[0]
    assert captured["host"] == "192.168.1.1" and captured["username"] == "root"
    # The default DUT target is the client's gateway IP, never the AP BSSID.
    assert "-I phy1-sta0 -c 1 -W 1 10.0.0.1" in captured["cmd"]
    assert "aa:bb:cc:dd:ee:ff" not in captured["cmd"]
    # The default config resolves a real domain through the router's resolver,
    # with the lookup bounded by a shell-level wait (no `timeout` applet).
    assert "nslookup www.baidu.com >/dev/null 2>&1 &" in captured["cmd"].splitlines()
    assert row["ping_dut_rtt"] == pytest.approx(2.345)
    assert row["ping_wan_loss"] == 1.0
    assert row["rssi"] == -52 and row["tx_rate"] == pytest.approx(866.7)
    assert row["rx_bytes"] == 5000 and row["tx_bytes"] == 7000
    assert row["state"] == "online"


def test_sampler_default_probe_with_http_url_keeps_http_and_bandwidth(store, monkeypatch):
    """End-to-end framing: real builder script + stub router shell + sampler.

    With ``http_url`` configured both clients must keep their HTTP fields, and
    the netdev block after the HTTP lines must still feed rx_bps/tx_bps.
    """
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(0)],
        wired_statuses=[_wired_status(0)],
        netdevs={0: "phy1-sta0"},
        vif_bindings={0: {"ip": "10.0.0.2", "gateway": "10.0.0.1"}},
        wired_bindings={0: {"ip": "10.0.1.2", "gateway": "10.0.1.1"}},
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    targets = ProbeTargets(wan="8.8.8.8", http_url="http://example.com/health")
    expected_cmd = build_batch_command(
        targets, [("phy1-sta0", "10.0.0.1"), ("wcl0", "10.0.1.1")]
    )
    counters = iter([(5000, 7000, 8000, 9000), (6000, 8000, 8500, 9500)])

    def fake_ssh(host, username, cmd, *, timeout, script):
        assert host == "192.168.1.1" and username == "root"
        assert script == expected_cmd + "\n"
        phy_rx, phy_tx, wcl_rx, wcl_tx = next(counters)
        netdev = _netdev_text((phy_rx, phy_tx), (wcl_rx, wcl_tx))
        stdout = _stub_stdout(script, netdev=netdev)
        return SimpleNamespace(stdout=stdout, stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    sampler = MonitorSampler(fleet, store)  # default probe_fn == probes.probe_device
    sampler.targets = targets

    first_rows = sampler.sample_once(1000.0)
    second_rows = sampler.sample_once(1005.0)
    assert len(first_rows) == 2 and len(second_rows) == 2
    first = {(r["client_type"], r["index"]): r for r in first_rows}
    second = {(r["client_type"], r["index"]): r for r in second_rows}

    wireless = second[("wireless", 0)]
    wired = second[("wired", 0)]
    # HTTP parsed for both interfaces even though http_url is configured.
    assert wireless["http_code"] == 200 and wireless["http_ms"] == pytest.approx(123.456)
    assert wired["http_code"] == 204 and wired["http_ms"] == pytest.approx(50.0)
    assert wireless["dns_ok"] is True and wireless["dns_ms"] == pytest.approx(20.0)
    assert wired["dns_ok"] is True and wired["dns_ms"] == pytest.approx(20.0)
    # Netdev block still found: cumulative bytes and delta-derived rates for both.
    assert (wireless["rx_bytes"], wireless["tx_bytes"]) == (6000, 8000)
    assert (wired["rx_bytes"], wired["tx_bytes"]) == (8500, 9500)
    assert first[("wireless", 0)]["rx_bps"] is None
    assert first[("wired", 0)]["rx_bps"] is None
    assert wireless["rx_bps"] == pytest.approx(200.0)  # (6000-5000)/5s
    assert wireless["tx_bps"] == pytest.approx(200.0)  # (8000-7000)/5s
    assert wired["rx_bps"] == pytest.approx(100.0)  # (8500-8000)/5s
    assert wired["tx_bps"] == pytest.approx(100.0)  # (9500-9000)/5s
    assert wireless["state"] == "online" and wired["state"] == "online"
    assert wireless["ping_wan_loss"] == 1.0  # unreachable WAN never changes state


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


# ---------------------------------------------------------------------------
# Final fix wave A: DUT target = client gateway (never the AP's BSSID MAC)
# ---------------------------------------------------------------------------


def test_sampler_wireless_dut_uses_client_gateway_not_bssid(store):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(0, bssid="aa:bb:cc:dd:ee:ff")],
        netdevs={0: "phy1-sta0"},
        vif_bindings={0: {"ip": "10.0.0.2", "gateway": "10.0.0.1"}},
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    seen: list[list[tuple[str, str]]] = []

    def fake_probe(host, username, clients, targets):
        seen.append(list(clients))
        return {"phy1-sta0": _probe_payload()}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    rows = sampler.sample_once(100.0)

    assert seen == [[("phy1-sta0", "10.0.0.1")]]
    assert rows[0]["ping_dut_rtt"] == 1.5 and rows[0]["ping_dut_loss"] == 0.0
    # The real router probe would emit this ping: an IP, never the BSSID MAC.
    cmd = probes.build_batch_command(sampler.targets, seen[0])
    assert "-I phy1-sta0 -c 1 -W 1 10.0.0.1" in cmd
    assert "aa:bb:cc:dd:ee:ff" not in cmd


def test_sampler_without_gateway_keeps_client_and_skips_only_dut_probe(store):
    """A client with no resolvable gateway still runs WAN/DNS/HTTP probes."""
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(0, bssid="aa:bb:cc:dd:ee:ff")],
        netdevs={0: "phy1-sta0"},
        vif_bindings={},  # no DHCP binding/gateway learned yet
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )
    seen: list[list[tuple[str, str]]] = []

    def fake_probe(host, username, clients, targets):
        seen.append(list(clients))
        return {
            "phy1-sta0": _probe_payload(
                ping_dut_rtt=None,
                ping_dut_loss=None,
                ping_wan_rtt=25.0,
                ping_wan_loss=0.0,
            )
        }

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    rows = sampler.sample_once(100.0)

    # Not dropped: the iface is still probed, with an empty DUT address.
    assert seen == [[("phy1-sta0", "")]]
    assert len(rows) == 1
    row = rows[0]
    assert row["iface"] == "phy1-sta0"
    assert row["ping_dut_rtt"] is None and row["ping_dut_loss"] is None
    assert row["ping_wan_rtt"] == 25.0 and row["ping_wan_loss"] == 0.0
    assert row["dns_ok"] is True and row["http_code"] == 200
    # The generated script has no DUT ping line for the empty target but keeps
    # the WAN/DNS/HTTP probes and parses back to None DUT fields.
    cmd = probes.build_batch_command(sampler.targets, seen[0])
    stdout = _run_generated_script(
        cmd,
        stations={"phy1-sta0": _station_dump()},
        pings={("phy1-sta0", sampler.targets.wan): _ping_ok("25.0")},
        dns_results={"www.baidu.com": (0, 20)},
    )
    parsed = parse_batch_output(stdout)["phy1-sta0"]
    assert parsed["ping_dut_rtt"] is None and parsed["ping_dut_loss"] is None
    assert parsed["ping_wan_rtt"] == pytest.approx(25.0)
    assert parsed["dns_ok"] is True


def test_sampler_wired_dut_prefers_gateway_and_falls_back_to_host(store):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        host="192.168.1.1",
        wired_statuses=[_wired_status(0), _wired_status(1, ip="10.0.1.3")],
        wired_bindings={0: {"ip": "10.0.1.2", "gateway": "10.0.1.1"}},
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
    rows = sampler.sample_once(100.0)

    # Client 0 has a learned gateway -> that gateway; client 1 has no binding
    # yet -> the device host as fallback.
    assert seen == [[("wcl0", "10.0.1.1"), ("wcl1", "192.168.1.1")]]
    assert len(rows) == 2


def test_sampler_wired_negotiated_rate_uses_link_speed(store):
    """Wired clients have no iw station dump (RSSI stays None -> '—'), but they
    do have a negotiated rate: the Ethernet link speed from
    `network.device status` (carried as link_speed on the wired status)."""
    events = _RecordingBus()
    wired0 = {**_wired_status(0), "link_speed": 1000}
    wired1 = _wired_status(1, ip="10.0.1.3")  # no link_speed known -> stays None
    session = _FakeSession(
        "a",
        host="192.168.1.1",
        wired_statuses=[wired0, wired1],
        wired_bindings={
            0: {"ip": "10.0.1.2", "gateway": "10.0.1.1"},
            1: {"ip": "10.0.1.3", "gateway": "10.0.1.1"},
        },
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )

    def fake_probe(host, username, clients, targets):
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    rows = sampler.sample_once(100.0)
    by = {r["index"]: r for r in rows}

    assert by[0]["tx_rate"] == 1000
    assert by[1]["tx_rate"] is None
    assert by[0]["rx_rate"] is None
    assert by[0]["rssi"] is None  # wired has no RSSI -> the UI shows '—'


def test_sampler_resolves_bindings_once_per_session_per_sample(store):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        vif_statuses=[_vif_status(0), _vif_status(1, ip="10.0.0.3")],
        wired_statuses=[_wired_status(0), _wired_status(1)],
        netdevs={0: "phy1-sta0", 1: "phy1-sta1"},
        vif_bindings={
            0: {"ip": "10.0.0.2", "gateway": "10.0.0.1"},
            1: {"ip": "10.0.0.3", "gateway": "10.0.0.1"},
        },
        wired_bindings={
            0: {"ip": "10.0.1.2", "gateway": "10.0.1.1"},
            1: {"ip": "10.0.1.3", "gateway": "10.0.1.1"},
        },
    )
    fleet = _FakeFleet(
        events,
        {"a": session},
        records={"a": _FakeRecord("a", "192.168.1.1", "A")},
    )

    def fake_probe(host, username, clients, targets):
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    rows = sampler.sample_once(100.0)
    assert len(rows) == 4
    # Once per session per sample, not once per client (4 clients here).
    assert session.manager.vif_bindings_calls == 1
    assert session.wired_manager.client_bindings_calls == 1


def test_sampler_binding_errors_are_guarded(store):
    events = _RecordingBus()
    session = _FakeSession(
        "a",
        host="192.168.1.1",
        vif_statuses=[_vif_status(0)],
        wired_statuses=[_wired_status(0)],
        netdevs={0: "phy1-sta0"},
    )

    def boom():
        raise RuntimeError("ubus dump failed")

    session.manager.get_vif_bindings = boom  # type: ignore[method-assign]
    session.wired_manager.get_client_bindings = boom  # type: ignore[method-assign]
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
    rows = sampler.sample_once(100.0)

    # Bindings failing is not fatal: wireless keeps running without a DUT,
    # wired falls back to the host, and both rows are still recorded.
    assert seen == [[("phy1-sta0", ""), ("wcl0", "192.168.1.1")]]
    assert len(rows) == 2
    assert all(row["ping_wan_loss"] == 1.0 for row in rows)


# ---------------------------------------------------------------------------
# Final fix wave E: bounded device concurrency, parallel batch, anchored cadence
# ---------------------------------------------------------------------------


def test_probe_device_timeout_is_independent_of_client_count(monkeypatch):
    timeouts: list[int] = []

    def fake_ssh(host, username, cmd, *, timeout, script):
        timeouts.append(timeout)
        markers = re.findall(r"^echo (@@\S+)$", script, re.M)
        stdout = "".join(f"{marker}\n#END\n" for marker in markers)
        return SimpleNamespace(stdout=stdout, stderr="", returncode=0)

    monkeypatch.setattr(probes, "ssh_exec", fake_ssh)
    targets = ProbeTargets(dns="example.com", http_url="http://example.com/health")
    one = [("phy1-sta0", "10.0.0.1")]
    many = [(f"phy1-sta{i}", "10.0.0.1") for i in range(40)]

    probes.probe_device("h", "u", one, targets)
    probes.probe_device("h", "u", many, targets)

    assert len(timeouts) == 2
    # Parallel per-client probes: the SSH budget covers one client's probe
    # window, never 40 × per-client (which would be hundreds of seconds).
    assert timeouts[0] == timeouts[1] == 14


def test_sampler_bounds_device_concurrency_and_overlaps_devices(store):
    events = _RecordingBus()
    count = 12
    sessions = {
        f"dev-{i}": _FakeSession(
            f"dev-{i}",
            host=f"10.0.0.{i + 1}",
            vif_statuses=[_vif_status(0)],
            netdevs={0: "phy1-sta0"},
        )
        for i in range(count)
    }
    records = {
        f"dev-{i}": _FakeRecord(f"dev-{i}", f"10.0.0.{i + 1}", f"dev-{i}")
        for i in range(count)
    }
    fleet = _FakeFleet(events, sessions, records=records)
    lock = threading.Lock()
    active = 0
    peak = 0

    def slow_probe(host, username, clients, targets):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.1)
        finally:
            with lock:
                active -= 1
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=slow_probe)
    started = time.monotonic()
    rows = sampler.sample_once(100.0)
    elapsed = time.monotonic() - started

    assert len(rows) == count
    # Bounded concurrency: never more than 4 devices in flight, but clearly
    # more than one (serial would be 12 × 0.1 s = 1.2 s; 4 workers ≈ 0.3 s).
    assert 2 <= peak <= SAMPLER_MAX_WORKERS
    assert elapsed < 1.1
    # Rows still land in scope order despite the worker pool.
    assert [row["device_id"] for row in rows] == [f"dev-{i}" for i in range(count)]


def test_sampler_isolates_a_failing_device_in_the_worker_pool(store, monkeypatch):
    events = _RecordingBus()
    sessions = {
        device_id: _FakeSession(
            device_id,
            vif_statuses=[_vif_status(0)],
            netdevs={0: "phy1-sta0"},
        )
        for device_id in ("a", "b", "c")
    }
    records = {
        device_id: _FakeRecord(device_id, "10.0.0.1", device_id) for device_id in sessions
    }
    fleet = _FakeFleet(events, sessions, records=records)

    def fake_probe(host, username, clients, targets):
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    real_build = sampler._build_rows

    def flaky_build(device_id, session, ts):
        if device_id == "b":
            raise RuntimeError("broken session")
        return real_build(device_id, session, ts)

    monkeypatch.setattr(sampler, "_build_rows", flaky_build)
    rows = sampler.sample_once(100.0)
    assert [row["device_id"] for row in rows] == ["a", "c"]
    assert store.query(["b"], 0.0, 1e12) == []


def test_sampler_slow_metadata_does_not_block_healthy_devices_or_next_round(store):
    """B3: per-device metadata hang must not freeze writes for the whole round."""
    events = _RecordingBus()
    slow_started = threading.Event()
    slow_release = threading.Event()
    slow_session = _FakeSession(
        "slow",
        host="10.0.0.2",
        vif_statuses=[_vif_status(0)],
        netdevs={0: "phy1-sta0"},
    )
    healthy_session = _FakeSession(
        "healthy",
        host="10.0.0.1",
        vif_statuses=[_vif_status(0)],
        netdevs={0: "phy1-sta0"},
    )
    real_get_netdevs = slow_session.manager.get_vif_netdevs

    def hanging_netdevs():
        slow_started.set()
        assert slow_release.wait(5.0)
        return real_get_netdevs()

    slow_session.manager.get_vif_netdevs = hanging_netdevs  # type: ignore[method-assign]
    fleet = _FakeFleet(
        events,
        {"slow": slow_session, "healthy": healthy_session},
        records={
            "slow": _FakeRecord("slow", "10.0.0.2", "Slow"),
            "healthy": _FakeRecord("healthy", "10.0.0.1", "Healthy"),
        },
        scope_ids=["slow", "healthy"],
    )
    probed_hosts: list[str] = []

    def fake_probe(host, username, clients, targets):
        probed_hosts.append(host)
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, interval_s=0.2, probe_fn=fake_probe)
    round_started = time.monotonic()
    round_result: dict = {}

    def run_round() -> None:
        round_result["rows"] = sampler.sample_once(100.0)
        round_result["elapsed"] = time.monotonic() - round_started

    round_thread = threading.Thread(target=run_round, daemon=True)
    round_thread.start()
    # The healthy device's row is written while the slow metadata call is still
    # blocked — not after the slow worker (or the round budget) finishes.
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and not store.query(["healthy"], 95.0, 105.0):
        time.sleep(0.005)
    healthy_wait = time.monotonic() - round_started
    round_thread.join(timeout=2.0)
    assert not round_thread.is_alive()
    rows = round_result["rows"]
    elapsed = round_result["elapsed"]

    # The healthy device completed and was written while the slow one is still
    # stuck in get_vif_netdevs; the round returned after its bounded budget.
    assert slow_started.is_set()
    assert not slow_release.is_set()
    assert healthy_wait < 0.2
    assert [row["device_id"] for row in rows] == ["healthy"]
    assert len(store.query(["healthy"], 95.0, 105.0)) == 1
    assert store.query(["slow"], 95.0, 105.0) == []
    assert elapsed < 1.0
    assert probed_hosts == ["10.0.0.1"]

    # The next round is not blocked: the still-in-flight slow device is skipped
    # and the healthy device is sampled again immediately.
    second_started = time.monotonic()
    second_rows = sampler.sample_once(100.2)
    second_elapsed = time.monotonic() - second_started
    assert [row["device_id"] for row in second_rows] == ["healthy"]
    assert second_rows[0]["ts"] == 100.2
    assert second_elapsed < 0.2
    assert probed_hosts == ["10.0.0.1", "10.0.0.1"]  # slow was not re-submitted
    assert "slow" in sampler._inflight

    # Once the slow call finally returns, its daemon worker commits the late
    # rows itself (the sample is not lost), and the device becomes eligible
    # for the next round again.
    slow_release.set()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and not store.query(["slow"], 95.0, 105.0):
        time.sleep(0.01)
    late_rows = store.query(["slow"], 95.0, 105.0)
    assert len(late_rows) == 1 and late_rows[0]["ts"] == 100.0
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and "slow" in sampler._inflight:
        time.sleep(0.01)
    assert "slow" not in sampler._inflight
    assert any(
        ev["type"] == "monitor" and ev["device_id"] == "slow" for ev in events.published
    )

    third_rows = sampler.sample_once(100.4)
    assert {row["device_id"] for row in third_rows} == {"slow", "healthy"}


def test_sampler_records_per_device_build_failures_and_rate_limits_warning(
    store, caplog, monkeypatch
):
    """M11: a per-device build error is counted and warned about (rate-limited)."""
    events = _RecordingBus()
    sessions = {
        "bad": _FakeSession("bad", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"}),
        "good": _FakeSession(
            "good", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"}
        ),
    }
    records = {device_id: _FakeRecord(device_id, "10.0.0.1", device_id) for device_id in sessions}
    fleet = _FakeFleet(events, sessions, records=records)

    def fake_probe(host, username, clients, targets):
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, probe_fn=fake_probe)
    real_build = sampler._build_rows

    def flaky_build(device_id, session, ts):
        if device_id == "bad":
            raise RuntimeError("metadata exploded")
        return real_build(device_id, session, ts)

    monkeypatch.setattr(sampler, "_build_rows", flaky_build)
    logger_name = monitor_module.__name__
    with caplog.at_level(logging.WARNING, logger=logger_name):
        rows = sampler.sample_once(100.0)
    assert [row["device_id"] for row in rows] == ["good"]
    assert sampler.build_failures == {"bad": 1}
    warnings = [rec for rec in caplog.records if rec.name == logger_name]
    assert len(warnings) == 1
    assert "bad" in warnings[0].getMessage()
    assert "metadata exploded" in warnings[0].getMessage()

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=logger_name):
        sampler.sample_once(105.0)
    assert sampler.build_failures["bad"] == 2
    # Rate-limited: the counter grows but the warning is not repeated per round.
    assert [rec for rec in caplog.records if rec.name == logger_name] == []


def test_wait_next_round_waits_only_the_remaining_interval(store):
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events, {"a": session}, records={"a": _FakeRecord("a", "10.0.0.1", "A")}
    )
    sampler = MonitorSampler(fleet, store, interval_s=2.0)
    started = time.monotonic()
    # Simulate a round that already took 1.8 s: only ~0.2 s of the 2 s interval
    # remains, not another full interval.
    sampler._wait_next_round(started - 1.8)
    elapsed = time.monotonic() - started
    assert 0.05 <= elapsed < 1.2


def test_sampler_run_schedules_from_round_start(store):
    """Slow rounds must not add a full interval on top of their duration."""
    events = _RecordingBus()
    session = _FakeSession("a", vif_statuses=[_vif_status(0)], netdevs={0: "phy1-sta0"})
    fleet = _FakeFleet(
        events, {"a": session}, records={"a": _FakeRecord("a", "10.0.0.1", "A")}
    )
    starts: list[float] = []

    def slow_probe(host, username, clients, targets):
        starts.append(time.monotonic())
        time.sleep(0.3)  # round duration close to the 0.4 s interval
        return {iface: _probe_payload() for iface, _ in clients}

    sampler = MonitorSampler(fleet, store, interval_s=0.4, probe_fn=slow_probe)
    sampler.start()
    try:
        deadline = time.monotonic() + 5.0
        while len(starts) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        sampler.stop()
        sampler.join(timeout=2.0)
    assert len(starts) >= 3, f"only {len(starts)} rounds ran"
    assert not sampler.is_alive()
    gaps = [second - first for first, second in zip(starts, starts[1:], strict=False)]
    # Anchored: round starts are ~0.4 s apart. Old after-round wait would make
    # them ~0.7 s apart (0.3 s round + 0.4 s sleep).
    assert all(gap < 0.65 for gap in gaps), gaps


# ---------------------------------------------------------------------------
# Final fix wave D/F: persisted events, bounded queries, chunked iteration
# ---------------------------------------------------------------------------


def test_event_bus_log_sink_persists_events_across_store_reopen(tmp_path):
    db_path = tmp_path / "monitor.sqlite"
    store = MonitorStore(db_path)
    bus = EventBus()
    bus.set_log_sink(store.insert_event)
    try:
        bus.publish(
            {
                "type": "log",
                "ts": 100.0,
                "device_id": "dev-a",
                "level": "INFO",
                "text": "persisted line",
            }
        )
        bus.publish({"type": "scope", "ids": ["dev-a"]})  # non-log: not persisted
        bus.publish({"type": "log", "ts": "bad", "device_id": "dev-a", "text": "no ts"})
    finally:
        store.close()

    # A brand new store instance on the same file (a restart) still has it.
    reopened = MonitorStore(db_path)
    try:
        events = list(reopened.iter_events(["dev-a"], 0.0, 1000.0))
        assert events == [
            {
                "type": "log",
                "ts": 100.0,
                "device_id": "dev-a",
                "level": "INFO",
                "text": "persisted line",
            }
        ]
    finally:
        reopened.close()


def test_event_bus_log_sink_failure_is_swallowed():
    bus = EventBus()

    def broken_sink(event):
        raise RuntimeError("database is locked")

    bus.set_log_sink(broken_sink)
    event = {"type": "log", "ts": 1.0, "device_id": "dev-a", "level": "INFO", "text": "x"}
    bus.publish(event)  # must not raise
    assert bus.history() == [event]
    bus.set_log_sink(None)
    bus.publish({"type": "log", "ts": 2.0, "device_id": "dev-a", "text": "y"})
    assert len(bus.history()) == 2


def test_existing_database_gains_events_table_and_persists(tmp_path):
    """An older monitor.sqlite (no events table) is migrated on open."""
    db_path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.commit()
    conn.close()

    store = MonitorStore(db_path)
    try:
        assert store.insert_event(
            {"type": "log", "ts": 50.0, "device_id": "dev-a", "level": "WARN", "text": "migrated"}
        )
        assert not store.insert_event({"type": "log", "ts": None, "device_id": "dev-a"})
        events = list(store.iter_events(["dev-a"], 0.0, 100.0))
        assert [(e["text"], e["level"]) for e in events] == [("migrated", "WARN")]
    finally:
        store.close()

    raw = sqlite3.connect(db_path)
    try:
        tables = {
            row[0] for row in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        raw.close()
    assert "events" in tables


def test_iter_events_filters_by_device_range_and_order(store):
    payloads = [
        ("dev-a", 100.0, "a-early", "INFO"),
        ("dev-b", 105.0, "b-mid", "WARN"),
        ("dev-a", 105.0, "a-mid", "ERROR"),
        ("dev-a", 110.0, "a-late", "DEBUG"),
        ("dev-a", 99.999, "a-too-early", "INFO"),
        ("dev-a", 110.001, "a-too-late", "INFO"),
    ]
    for device_id, ts, text, level in payloads:
        store.insert_event(
            {"type": "log", "ts": ts, "device_id": device_id, "level": level, "text": text}
        )
    events = list(store.iter_events(["dev-a"], 100.0, 110.0, chunk_size=2))
    assert [(e["text"], e["level"]) for e in events] == [
        ("a-early", "INFO"),
        ("a-mid", "ERROR"),
        ("a-late", "DEBUG"),
    ]
    assert all(e["device_id"] == "dev-a" and e["type"] == "log" for e in events)
    assert list(store.iter_events([], 0.0, 1000.0)) == []


def test_query_limit_returns_most_recent_rows_in_ascending_order(store):
    base = 1000.0
    rows = [
        _sample(ts=base + i * 5.0, index=i, iface=f"phy1-sta{i}")
        for i in range(10)
    ]
    store.insert(rows)

    latest = store.query(["a"], 0.0, 1e12, limit=3)
    assert [row["index"] for row in latest] == [7, 8, 9]
    assert [row["ts"] for row in latest] == [base + 35.0, base + 40.0, base + 45.0]
    assert store.query(["a"], 0.0, 1e12, limit=0) == []
    assert len(store.query(["a"], 0.0, 1e12)) == 10
    # The same "most recent N" cap works on the 1-minute rollup path.
    rollup = store.query(["a"], 0.0, 1e12, bucket_s=60, limit=1)
    assert len(rollup) == 1 and rollup[0]["ts"] == 1020.0


def test_query_client_type_filter_applies_to_raw_and_rollup(store):
    base = 1000.0
    store.insert(
        [
            _sample(ts=base, client_type="wireless", index=0, rx_bps=100.0),
            _sample(
                ts=base,
                client_type="wired",
                index=1,
                iface="wcl1",
                mac="02:00:00:00:00:02",
                rx_bps=20.0,
            ),
        ]
    )
    raw = store.query(["a"], 0.0, 1e12, bucket_s=5, client_type="wired")
    assert [(row["client_type"], row["index"]) for row in raw] == [("wired", 1)]
    rollup = store.query(["a"], 0.0, 1e12, bucket_s=60, client_type="wireless")
    assert [(row["client_type"], row["index"]) for row in rollup] == [("wireless", 0)]


def test_iter_query_streams_all_rows_in_order_across_chunks(store):
    base = 1000.0
    store.insert(
        [
            _sample(ts=base + i * 5.0, index=i, iface=f"phy1-sta{i}")
            for i in range(7)
        ]
    )
    expected = store.query(["a"], 0.0, 1e12)
    streamed = list(store.iter_query(["a"], 0.0, 1e12, chunk_size=2))
    assert streamed == expected
    assert len(streamed) == 7
    assert list(store.iter_query([], 0.0, 1e12)) == []


def test_sample_spanning_same_mac_remount_is_unassigned(store, monkeypatch):
    identity = ClientIdentity(0, "02:00:00:00:00:0a")
    old_id = store.observe_mounts(
        "a", "wireless", [identity], observed_at=100.0, source="created", complete=False
    )[0]

    class ReportSampleSession:
        device_id = "a"
        host = "192.168.1.1"
        username = "root"
        manager = SimpleNamespace(get_vif_netdevs=lambda: {0: "phy1-sta0"})
        wired_manager = None

        def __init__(self):
            self.current_id = old_id
            self.current_mac = identity.mac
            self.rows = [{**_vif_status(0), "report_mount_id": old_id}]

        def report_sample_snapshot(self):
            return [dict(row) for row in self.rows], []

        def is_report_mount_current(self, client_type, index, mount_id):
            return (
                client_type == "wireless"
                and index == 0
                and mount_id == self.current_id
                and self.current_mac == identity.mac
            )

    session = ReportSampleSession()
    events = _RecordingBus()
    fleet = _FakeFleet(
        events, {"a": session}, records={"a": _FakeRecord("a", "192.168.1.1", "A")}
    )
    entered, release = threading.Event(), threading.Event()

    def paused_probe(host, username, clients, targets):
        entered.set()
        assert release.wait(5.0)
        return {"phy1-sta0": _probe_payload()}

    sampler = MonitorSampler(fleet, store, probe_fn=paused_probe)
    worker_time = {"now": 120.0}
    monkeypatch.setattr(monitor_module.time, "time", lambda: worker_time["now"])
    result: dict = {}
    sampling = threading.Thread(target=lambda: result.update(rows=sampler.sample_once(119.0)))
    sampling.start()
    try:
        assert entered.wait(2.0)
        store.observe_mounts(
            "a", "wireless", [], observed_at=121.0, source="deleted", complete=True
        )
        new_id = store.observe_mounts(
            "a", "wireless", [identity], observed_at=122.0, source="created", complete=False
        )[0]
        session.current_id = new_id
        session.rows[0]["report_mount_id"] = new_id
        release.set()
        sampling.join(timeout=3.0)
        assert not sampling.is_alive()
    finally:
        release.set()
        sampling.join(timeout=3.0)

    first = result["rows"][0]
    assert first["ts"] == 119.0
    assert first["report_observed_at"] == 120.0
    assert first["report_mount_id"] is None

    worker_time["now"] = 124.0
    monkeypatch.setattr(sampler, "_probe_fn", lambda *args: {"phy1-sta0": _probe_payload()})
    second = sampler.sample_once(125.0)[0]
    assert second["ts"] == 125.0
    assert second["report_observed_at"] == 124.0
    assert second["report_mount_id"] == new_id
