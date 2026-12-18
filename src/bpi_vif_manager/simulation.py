"""Download-simulation protocol layer: build device-side shell commands and
parse their output. Pure functions (standard library only).

The device-side contract (busybox ash on OpenWrt):

* ``build_start_command`` truncates the state files, then for every target
  runs a *backgrounded group* holding one ``curl`` bound to that client's
  IP. The group records curl's own PID (so ``build_stop_command`` kills the
  downloads, not their wrappers) and appends ``<index>:<exit code>`` to the
  status file when curl finishes.
* ``build_poll_command`` prints the filtered ``/proc/net/dev`` lines, a
  separator, then the status file contents.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

# Browser UA: some mirrors reject embedded-client UAs (anti-leech).
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

POLL_SEP = "---sim-status---"

_RX_RE = re.compile(r"^\s*(\S+):\s+(\d+)")
_STATUS_RE = re.compile(r"^(\d+):(\d+)$")
_WCL_RE = re.compile(r"^wcl\d+$")


@dataclass
class DownloadTarget:
    """One simulated client: download bound to *ip* on interface *iface*."""

    index: int
    iface: str
    ip: str
    mac: str = ""


def rate_limit_arg(mbps: float) -> str:
    """Mbps -> curl ``--limit-rate`` argument (1.0 Mbps -> ``128K``)."""
    return f"{max(1, round(mbps * 128))}K"


def build_start_command(
    targets: list[DownloadTarget],
    url: str,
    rate_arg: str,
    status_path: str,
    pid_path: str,
    reset: bool = True,
) -> str:
    """Shell command launching every target's download concurrently.

    ``reset=True`` (first chunk of a run) truncates the state files first;
    refill chunks pass ``reset=False`` so finished clients' exit codes and
    recorded PIDs survive.

    Each target runs in a background group that is *detached from the ssh
    session*: the group's stdio is redirected to /dev/null (otherwise the
    ssh session's pipes stay open until every download ends and the ssh
    call blocks/超时) and SIGHUP is ignored (dropbear HUPs the session on
    disconnect; ``trap '' HUP`` gives the same survival guarantee as nohup
    while keeping every user value single-quoted). Groups are joined with
    spaces: ``"&"`` is itself a command separator, so ``"; "`` after it
    would be a shell syntax error.
    """
    q = shlex.quote
    head = []
    if reset:
        head += [f": > {q(status_path)}", f": > {q(pid_path)}"]
    groups = []
    for t in targets:
        curl = (
            f"curl -k -L -A {q(USER_AGENT)} --interface {q(t.ip)} "
            f"--limit-rate {q(rate_arg)} -o /dev/null {q(url)}"
        )
        groups.append(
            f"{{ trap '' HUP; {curl} >/dev/null 2>&1 & echo $! >> {q(pid_path)}; "
            f"wait $!; echo {q(str(t.index))}:$? >> {q(status_path)}; "
            f"}} >/dev/null 2>&1 </dev/null &"
        )
    tail = " ".join(groups)
    return f"{'; '.join(head)}; {tail}" if head else tail


def build_stop_command(pid_path: str) -> str:
    """Kill every recorded curl PID; tolerant of dead PIDs and empty file."""
    return f"while read p; do kill $p 2>/dev/null; done < {shlex.quote(pid_path)}"


def build_poll_command(status_path: str, ifaces: list[str]) -> str:
    q = shlex.quote
    pattern = "|".join(re.escape(i) for i in ifaces) or r"wcl[0-9]+"
    return (
        f"grep -E {q('^[[:space:]]*(' + pattern + '):')} /proc/net/dev; "
        f"echo {q(POLL_SEP)}; "
        f"cat {q(status_path)} 2>/dev/null"
    )


def parse_rx_bytes(
    proc_net_dev_text: str,
    ifaces: list[str] | None = None,
) -> dict[str, int]:
    """``/proc/net/dev`` RX bytes per interface.

    ``ifaces=None`` preserves the legacy behavior: only ``wclN`` wired
    interfaces are parsed. With an explicit list, exactly the named
    interfaces present in the text are returned (``phyN-staM`` wireless
    netdevs included); interfaces missing from the text are skipped.
    """
    out: dict[str, int] = {}
    wanted = set(ifaces) if ifaces is not None else None
    for line in proc_net_dev_text.splitlines():
        m = _RX_RE.match(line)
        if not m:
            continue
        name, nbytes = m.group(1), int(m.group(2))
        if wanted is None:
            if _WCL_RE.match(name):
                out[name] = nbytes
        elif name in wanted:
            out[name] = nbytes
    return out


def parse_statuses(status_text: str) -> dict[int, int]:
    """``<index>:<exit code>`` lines -> {index: exit_code}; junk ignored."""
    out: dict[int, int] = {}
    for line in status_text.splitlines():
        m = _STATUS_RE.match(line.strip())
        if m:
            out[int(m.group(1))] = int(m.group(2))
    return out
