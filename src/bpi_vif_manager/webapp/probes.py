"""Per-client probe commands and parsers for the fleet monitor.

The sampler turns a device's clients into one SSH batch: for every client
interface it dumps the wireless station info, pings the DUT (the client's
gateway — spec §5.6; never the AP's BSSID MAC) and the WAN target, optionally
resolves the configured DNS domain (through the router's default resolver) and
runs an HTTP request, and finally dumps ``/proc/net/dev`` for the byte counters.
Everything is parsed from plain text so a failed probe is data (``None`` fields
/ ``loss == 1.0``), never an exception reaching the sampler.

Each client runs in a separate background subshell. The collector sends a
client's section as soon as its file is complete and stops at a shared deadline.
The SSH client retains complete sections after a timeout and retries clients
whose sections were missing.

Wire format (all on stdout, one SSH call per device)::

    @@<iface>                 section start for one client interface
    <iw dev <iface> station dump>
    #DUT
    <ping output for the client -> DUT/gateway link, empty when no DUT is known>
    #WAN
    <ping output for the client -> WAN link>
    #DNS                      only when targets.dns is set
    DNS <nslookup exit code> <elapsed ms>
    #HTTP                     only when targets.http_url is set
    <curl http_code> <time_total seconds>
    ...
    #END                      completed client section
    ##NETDEV
    <cat /proc/net/dev>

Every output block is newline-terminated: in particular the curl ``-w`` format
ends with ``\\n`` (curl itself does not append one), otherwise the next
``@@<iface>`` / ``##NETDEV`` marker would be glued onto the HTTP result line.
"""

from __future__ import annotations

import logging
import re
import shlex
from dataclasses import dataclass
from subprocess import TimeoutExpired

from bpi_vif_manager.ssh_utils import ssh_exec

logger = logging.getLogger(__name__)

# Sub-section markers inside one ``@@<iface>`` section. ``#DUT``/``#WAN`` are
# quoted in the shell script: an unquoted ``#`` would start a shell comment.
_SUBMARK_RE = re.compile(r"^#(DUT|WAN|DNS|HTTP)\s*$")
_IFACE_HEADER_RE = re.compile(r"^@@(\S+)\s*$")
_RTT_RE = re.compile(r"(?:rtt|round-trip)\s+min/avg/max(?:/mdev)?\s*=\s*([\d.]+)/([\d.]+)/([\d.]+)")
_LOSS_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+packet loss")
_TX_RATE_RE = re.compile(r"^\s*tx bitrate:\s*([\d.]+)\s*MBit/s", re.M)
_RX_RATE_RE = re.compile(r"^\s*rx bitrate:\s*([\d.]+)\s*MBit/s", re.M)
_SIGNAL_RE = re.compile(r"^\s*signal:\s*(-?\d+)", re.M)
_DNS_RESULT_RE = re.compile(r"^\s*DNS\s+(\d+)\s+(\d+(?:\.\d+)?)\s*$", re.M)
_HTTP_RESULT_RE = re.compile(r"^\s*(\d{3})\s+(\d+(?:\.\d+)?)\s*$", re.M)

# Hard upper bound for one DNS lookup on the router. Enforced by a shell
# watchdog that kills the background nslookup — the ImmortalWrt BusyBox builds
# on the test routers have no ``timeout`` applet. Mirrors the per-client 3 s
# DNS budget in probe_device's SSH timeout estimate.
DNS_TIMEOUT_S = 3
# Hard upper bound for one HTTP request on the router (curl --max-time).
HTTP_TIMEOUT_S = 3


@dataclass(frozen=True)
class ProbeTargets:
    """Probe destinations; ``dut == ""`` means "the client's own gateway"."""

    # "" -> the client's gateway, resolved per client from the router-side DHCP
    # binding (wireless: get_vif_bindings, wired: get_client_bindings; the wired
    # device host is only a fallback when no binding is known). The AP's BSSID
    # is a MAC address and must never be used as a ping target.
    dut: str = ""
    wan: str = "223.5.5.5"
    dns: str = "www.baidu.com"  # domain name to resolve with the default resolver
    http_url: str = ""


def parse_ping(text: str) -> tuple[float | None, float | None]:
    """Return ``(avg_rtt_ms, loss_fraction)`` parsed from ping output.

    Handles iputils (``rtt min/avg/max/mdev = ...``) and BusyBox
    (``round-trip min/avg/max = ...``). Missing lines yield ``None``; total
    loss has no RTT line and therefore returns ``(None, 1.0)``.
    """
    rtt_match = _RTT_RE.search(text or "")
    avg_rtt = float(rtt_match.group(2)) if rtt_match else None
    loss_match = _LOSS_RE.search(text or "")
    loss: float | None = None
    if loss_match:
        loss = min(1.0, max(0.0, float(loss_match.group(1)) / 100.0))
    return avg_rtt, loss


def parse_netdev(text: str) -> dict[str, tuple[int, int]]:
    """Parse ``/proc/net/dev`` into ``iface -> (rx_bytes, tx_bytes)``."""
    out: dict[str, tuple[int, int]] = {}
    for line in (text or "").splitlines():
        if ":" not in line:
            continue
        iface, _, rest = line.partition(":")
        fields = rest.split()
        if len(fields) < 9:
            continue
        try:
            rx_bytes = int(fields[0])
            tx_bytes = int(fields[8])
        except ValueError:
            continue
        out[iface.strip()] = (rx_bytes, tx_bytes)
    return out


def parse_station_dump(text: str) -> dict[str, float | int | None]:
    """Parse ``iw dev <iface> station dump`` into link metrics for one client.

    ``signal`` (not ``signal avg``) becomes ``rssi`` in dBm; ``tx bitrate`` and
    ``rx bitrate`` become ``tx_rate``/``rx_rate`` in MBit/s. Missing fields are
    ``None`` (e.g. a wired interface has no station dump).
    """
    tx_match = _TX_RATE_RE.search(text or "")
    rx_match = _RX_RATE_RE.search(text or "")
    signal_match = _SIGNAL_RE.search(text or "")
    return {
        "tx_rate": float(tx_match.group(1)) if tx_match else None,
        "rx_rate": float(rx_match.group(1)) if rx_match else None,
        "rssi": int(signal_match.group(1)) if signal_match else None,
    }


def _probe_body(targets: ProbeTargets, iface: str, dut: str) -> list[str]:
    """Shell lines probing one client interface (one ``@@<iface>`` section)."""
    lines: list[str] = []
    q_iface = shlex.quote(iface)
    lines.append(f"echo {shlex.quote('@@' + iface)}")
    # Harmless on wired interfaces (iw errors on stderr, suppressed): only
    # wireless ifaces have a station entry, and wired rows ignore the fields.
    lines.append(f"iw dev {q_iface} station dump 2>/dev/null")
    # During DHCP, BusyBox ping -I can issue ARP with another interface's
    # source address. Keep the station dump and counters, but leave this
    # client's probes unknown until it has its own IPv4 address.
    lines.append(f"ip -4 addr show dev {q_iface} 2>/dev/null | grep -q 'inet ' || exit 0")

    lines.append(f"echo {shlex.quote('#DUT')}")
    if dut:
        lines.append(f"ping -I {q_iface} -c 1 -W 1 {shlex.quote(dut)} 2>/dev/null")
    lines.append(f"echo {shlex.quote('#WAN')}")
    if targets.wan:
        lines.append(f"ping -I {q_iface} -c 1 -W 1 {shlex.quote(targets.wan)} 2>/dev/null")

    if targets.dns:
        lines.append(f"echo {shlex.quote('#DNS')}")
        # targets.dns is a domain name resolved through the router's default
        # resolver: ``nslookup <domain>`` with no explicit server argument.
        # A stalled resolver must not blow the SSH budget. The ImmortalWrt
        # BusyBox builds on the test routers have NO ``timeout`` applet, so the
        # bound is implemented in the shell itself: run nslookup in the
        # background, start a watchdog that kills it after DNS_TIMEOUT_S
        # seconds, `wait` for it (returns immediately with its real rc when the
        # lookup finishes early — the timing below stays accurate), then kill
        # the watchdog. A killed lookup has a non-zero rc -> dns_ok False.
        # Time it with /proc/uptime centiseconds (no date %N needed).
        lines.append("_dns_t0=$(cut -d' ' -f1 /proc/uptime | tr -d '.')")
        lines.append(f"nslookup {shlex.quote(targets.dns)} >/dev/null 2>&1 &")
        lines.append("_dns_pid=$!")
        lines.append(f"( sleep {DNS_TIMEOUT_S}; kill $_dns_pid 2>/dev/null ) &")
        lines.append("_dns_wd=$!")
        lines.append("wait $_dns_pid 2>/dev/null")
        lines.append("_dns_rc=$?")
        lines.append("kill $_dns_wd 2>/dev/null")
        lines.append("_dns_t1=$(cut -d' ' -f1 /proc/uptime | tr -d '.')")
        lines.append('echo "DNS $_dns_rc $(( (_dns_t1 - _dns_t0) * 10 ))"')

    if targets.http_url:
        lines.append(f"echo {shlex.quote('#HTTP')}")
        # curl -w does NOT append a newline: without the trailing \n in the
        # format the next @@iface / ##NETDEV marker would be glued to this
        # line and corrupt every later section of the batch output.
        lines.append(
            f"curl -s -o /dev/null -w '%{{http_code}} %{{time_total}}\\n' "
            f"--interface {q_iface} --max-time {HTTP_TIMEOUT_S} "
            f"{shlex.quote(targets.http_url)} 2>/dev/null"
        )
    return lines


def _probe_budget_s(targets: ProbeTargets) -> int:
    # Two 1 s pings, the optional bounded probes, and 2 s for router-side
    # commands and collection. SSH has its own connection and delivery margin.
    return 4 + (DNS_TIMEOUT_S if targets.dns else 0) + (HTTP_TIMEOUT_S if targets.http_url else 0)


_COLLECT_SECTIONS = r'''
read -r uptime _ </proc/uptime
deadline=$(( ${uptime%%.*} + budget ))
while [ -n "$pending" ]; do
    remaining=
    for index in $pending; do
        if [ -f "$probe_dir/$index" ]; then
            cat "$probe_dir/$index"
        else
            remaining="$remaining $index"
        fi
    done
    pending=$remaining
    [ -n "$pending" ] || break
    read -r uptime _ </proc/uptime
    [ "${uptime%%.*}" -lt "$deadline" ] || break
    sleep 1
done
'''


def build_batch_command(targets: ProbeTargets, clients: list[tuple[str, str]]) -> str:
    """Build one POSIX shell script probing every client from one SSH call.

    ``clients`` is ``[(iface, dut_addr)]``; ``dut_addr == ""`` means no DUT is
    known for that client (the DUT ping is skipped, the rest still runs). Every
    interface gets its own ``@@<iface>`` section: station dump, DUT ping, WAN
    ping and the optional DNS/HTTP probes. Only the collector writes to stdout,
    keeping each section contiguous even when they finish out of order.
    """
    if not clients:
        return "echo '##NETDEV'\ncat /proc/net/dev"

    lines = [
        "probe_dir=$(mktemp -d /tmp/bpi-probe.XXXXXX) || exit 1",
        'trap \'active=$(jobs -p); [ -z "$active" ] || kill $active 2>/dev/null; '
        'rm -f "$probe_dir"/*; rmdir "$probe_dir"\' EXIT',
        "trap 'exit 1' HUP INT TERM",
        "echo '##PROBE_START'",
    ]
    for index, (iface, dut) in enumerate(clients):
        file = f'"$probe_dir/{index}"'
        lines.append("(")
        # Rename after writing the trailer so the collector only sees finished files.
        lines.append(f"trap 'echo \"#END\"; mv {file}.part {file}' EXIT")
        lines.extend(_probe_body(targets, iface, dut))
        lines.append(f") > {file}.part 2>/dev/null &")
    lines.append(f"pending='{' '.join(map(str, range(len(clients))))}'")
    lines.append(f"budget={_probe_budget_s(targets)}")
    lines.extend(_COLLECT_SECTIONS.strip().splitlines())
    lines.append(f"echo {shlex.quote('##NETDEV')}")
    lines.append("cat /proc/net/dev")
    return "\n".join(lines)


def _split_sections(text: str) -> tuple[dict[str, str], str]:
    """Split batch stdout into ``{iface: body}`` and the netdev text."""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    cut = len(lines)
    for index, line in enumerate(lines):
        if line.strip() == "##NETDEV":
            cut = index
            break
    body_lines = lines[:cut]
    netdev_text = "\n".join(lines[cut + 1 :])

    sections: dict[str, str] = {}
    current: str | None = None
    buffer: list[str] = []
    for line in body_lines:
        header = _IFACE_HEADER_RE.match(line)
        if header:
            if current is not None:
                sections[current] = "\n".join(buffer)
            current = header.group(1)
            buffer = []
        elif current is not None:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer)
    return sections, netdev_text


def _subblocks(body: str) -> dict[str, str]:
    """Split one iface section into station/dut/wan/dns/http text blocks."""
    blocks: dict[str, str] = {"station": "", "dut": "", "wan": "", "dns": "", "http": ""}
    current = "station"
    for line in body.split("\n"):
        marker = _SUBMARK_RE.match(line)
        if marker:
            current = marker.group(1).lower()
            continue
        blocks[current] += line + "\n"
    return blocks


def _parse_dns(block: str) -> tuple[bool | None, float | None]:
    match = _DNS_RESULT_RE.search(block)
    if not match:
        return None, None
    return match.group(1) == "0", float(match.group(2))


def _parse_http(block: str) -> tuple[int | None, float | None]:
    match = _HTTP_RESULT_RE.search(block)
    if not match:
        return None, None
    code = int(match.group(1))
    elapsed_ms = round(float(match.group(2)) * 1000.0, 3)
    # curl reports "000" when no HTTP response was received: not a status code.
    return (code if code != 0 else None), elapsed_ms


def parse_batch_output(text: str) -> dict[str, dict]:
    """Parse batch stdout into ``iface -> probe fields``.

    Each interface maps to ``ping_dut_rtt``, ``ping_dut_loss``,
    ``ping_wan_rtt``, ``ping_wan_loss``, ``dns_ok``, ``dns_ms``, ``http_code``
    and ``http_ms``. Missing sections/fields are ``None``; no exception is
    raised for malformed output.
    """
    sections, _ = _split_sections(text)
    out: dict[str, dict] = {}
    for iface, body in sections.items():
        blocks = _subblocks(body)
        dut_rtt, dut_loss = parse_ping(blocks["dut"])
        wan_rtt, wan_loss = parse_ping(blocks["wan"])
        dns_ok, dns_ms = _parse_dns(blocks["dns"])
        http_code, http_ms = _parse_http(blocks["http"])
        out[iface] = {
            "ping_dut_rtt": dut_rtt,
            "ping_dut_loss": dut_loss,
            "ping_wan_rtt": wan_rtt,
            "ping_wan_loss": wan_loss,
            "dns_ok": dns_ok,
            "dns_ms": dns_ms,
            "http_code": http_code,
            "http_ms": http_ms,
        }
    return out


def probe_device(
    host: str,
    username: str,
    clients: list[tuple[str, str]],
    targets: ProbeTargets,
) -> dict[str, dict]:
    """Collect complete interface sections and retry any missing clients once."""
    pending = clients
    output: dict[str, dict] = {}
    counters: dict[str, tuple[int, int]] = {}
    issue = ""
    for _ in range(2):
        if not pending:
            break
        text, issue = _run_probe_batch(host, username, targets, pending)
        sections, netdev_text = _split_sections(text)
        counters.update(parse_netdev(netdev_text))
        for iface, metrics in parse_batch_output(text).items():
            body = sections[iface]
            if body.rstrip().rsplit("\n", 1)[-1] != "#END":
                continue
            output[iface] = {**metrics, **parse_station_dump(_subblocks(body)["station"])}
        pending = [(iface, dut) for iface, dut in pending if iface not in output]

    if pending:
        logger.warning(
            "SSH monitor sampling on %s missed %d/%d clients after retry (%s)",
            host, len(pending), len(clients), issue,
        )
    for iface, metrics in output.items():
        metrics["rx_bytes"], metrics["tx_bytes"] = counters.get(iface, (None, None))
    return output


def _run_probe_batch(
    host: str, username: str, targets: ProbeTargets, clients: list[tuple[str, str]]
) -> tuple[str, str]:
    """Keep stdout from a failed SSH transfer, ending at the last complete line."""
    script = build_batch_command(targets, clients) + "\n"
    try:
        result = ssh_exec(
            host, username, "sh -s", timeout=_probe_budget_s(targets) + 4, script=script
        )
    except TimeoutExpired as exc:
        partial = exc.stdout or b""
        text = partial.decode("utf-8", errors="replace") if isinstance(partial, bytes) else partial
        stage = "after" if "##PROBE_START" in text else "before"
        return text.rpartition("\n")[0] + "\n", f"SSH timed out {stage} router probe start"
    except OSError as exc:
        return "", type(exc).__name__
    text = result.stdout or ""
    if result.returncode:
        stage = "after" if "##PROBE_START" in text else "before"
        return text, f"SSH exited {result.returncode} {stage} router probe start"
    return text, "router probe deadline reached" if "##NETDEV" in text else "missing batch output"
