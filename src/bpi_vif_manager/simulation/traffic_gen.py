"""SSH-based traffic generation for VIF simulation."""

from __future__ import annotations

import re

from bpi_vif_manager.simulation._ssh import ssh_exec

# ---------------------------------------------------------------------------
# Built-in URL / target lists
# ---------------------------------------------------------------------------

WEB_URLS: list[str] = [
    "http://www.baidu.com",
    "http://news.baidu.com",
    "http://www.jd.com",
    "http://www.zhihu.com",
    "http://www.bilibili.com",
    "http://www.tmall.com",
    "http://www.taobao.com",
    "http://weibo.com",
]

DOWNLOAD_URLS: list[str] = [
    "http://mirrors.tencent.com/ubuntu/ls-lR.gz",
    "http://mirrors.huaweicloud.com/ubuntu/ls-lR.gz",
    "http://mirrors.aliyun.com/ubuntu/ls-lR.gz",
    "http://mirrors.tuna.tsinghua.edu.cn/ubuntu/ls-lR.gz",
    "http://cachefly.cachefly.net/10mb.test",
]

DNS_DOMAINS: list[str] = [
    "baidu.com",
    "qq.com",
    "taobao.com",
    "jd.com",
    "bilibili.com",
    "weibo.com",
]

PING_TARGETS: list[str] = [
    "192.168.31.1",
]


class TrafficGenerator:
    """Generates traffic on BPi VIFs via SSH commands."""

    def __init__(self, host: str, username: str = "root"):
        self._host = host
        self._username = username

    def _ssh_exec(self, cmd: str, timeout: int = 15) -> str:
        """Execute a command on BPi via SSH. Returns stdout."""
        try:
            result = ssh_exec(self._host, self._username, cmd, timeout=timeout)
            return result.stdout.strip()
        except Exception:
            return ""

    # ------------------------------------------------------------------
    # Command builders
    # ------------------------------------------------------------------

    def build_web_cmd(self, iface: str, url: str) -> str:
        """Build curl command for a single web request."""
        return f"curl -s -L --interface {iface} -o /dev/null -w '%{{http_code}}' -m 15 {url}"

    def build_download_cmd(self, iface: str, url: str, rate_mbps: float) -> str:
        """Build curl command for a rate-limited download."""
        rate = f"{int(rate_mbps)}M"
        return (
            f"curl -s -L --interface {iface} --limit-rate {rate} "
            f"-o /dev/null -w '%{{http_code}}' -m 30 {url}"
        )

    def build_dns_cmd(self, domain: str, dns_server: str) -> str:
        """Build nslookup command for a single DNS query."""
        return f"nslookup {domain} {dns_server} 2>/dev/null"

    def build_ping_cmd(self, source_ip: str, target: str) -> str:
        """Build ping command using source IP binding."""
        return f"ping -I {source_ip} -c 1 -W 3 {target}"

    # ------------------------------------------------------------------
    # Execution helpers
    # ------------------------------------------------------------------

    def exec_web(self, iface: str, url: str) -> bool:
        """Execute a web request and return True if HTTP 200."""
        cmd = self.build_web_cmd(iface, url)
        out = self._ssh_exec(cmd)
        return out == "200"

    def exec_download(self, iface: str, url: str, rate_mbps: float) -> bool:
        """Execute a download and return True if HTTP 200 or 206."""
        cmd = self.build_download_cmd(iface, url, rate_mbps)
        out = self._ssh_exec(cmd)
        return out in ("200", "206")

    def exec_dns(self, domain: str, dns_server: str) -> bool:
        """Execute a DNS lookup and return True if an answer was found."""
        cmd = self.build_dns_cmd(domain, dns_server)
        out = self._ssh_exec(cmd)
        return "Address" in out or "answer" in out.lower()

    def exec_ping(self, source_ip: str, target: str) -> bool:
        """Execute a ping and return True if 0% packet loss."""
        cmd = self.build_ping_cmd(source_ip, target)
        out = self._ssh_exec(cmd)
        return "0% packet loss" in out

    # ------------------------------------------------------------------
    # Policy routing
    # ------------------------------------------------------------------

    def get_gateway(self, iface: str) -> str:
        """Detect default gateway for an interface from the routing table.

        Runs ``ip route show default dev <iface>`` and parses the gateway.
        Returns empty string if parsing fails.
        """
        out = self._ssh_exec(f"ip route show default dev {iface}")
        match = re.search(r"via\s+(\S+)", out)
        if match:
            return match.group(1)
        return ""

    def setup_policy_routing(
        self, vif_ip: str, gateway: str, vif_iface: str, table_id: int
    ) -> bool:
        """Set up source-based routing for a VIF."""
        cmd = (
            f"ip rule add from {vif_ip} table {table_id} && "
            f"ip route add default via {gateway} dev {vif_iface} table {table_id}"
        )
        self._ssh_exec(cmd)
        return True  # SSH exec doesn't reliably return status

    def cleanup_policy_routing(self, vif_ip: str, table_id: int) -> None:
        """Remove source-based routing for a VIF."""
        cmd = (
            f"ip rule del from {vif_ip} table {table_id} 2>/dev/null; "
            f"ip route flush table {table_id} 2>/dev/null"
        )
        self._ssh_exec(cmd)

    # ------------------------------------------------------------------
    # Traffic stats & cleanup
    # ------------------------------------------------------------------

    def stop_all_traffic(self) -> None:
        """Kill all simulation traffic processes on BPi.

        Uses pkill with the ``bpi_sim_`` name prefix to only kill
        processes started by this module, avoiding collateral damage
        to unrelated curl/ping processes.
        """
        self._ssh_exec("pkill -f bpi_sim_ 2>/dev/null")

    def get_traffic_stats(self, iface: str) -> dict[str, int]:
        """Read /proc/net/dev for interface traffic counters."""
        out = self._ssh_exec(f"cat /proc/net/dev | grep '{iface}:'")
        if not out:
            return {"rx_bytes": 0, "tx_bytes": 0}
        parts = out.split()
        # Format: iface: rx_bytes rx_packets rx_errs ... tx_bytes tx_packets ...
        try:
            return {
                "rx_bytes": int(parts[1]),
                "tx_bytes": int(parts[9]),
            }
        except (IndexError, ValueError):
            return {"rx_bytes": 0, "tx_bytes": 0}
