# Simulation Refactor Design

## Overview

Refactor the business simulation module from user-configured server targets to built-in real-world business traffic. The simulation will generate realistic internet traffic through VIFs, with per-request success/failure tracking.

## Motivation

The current simulation requires users to set up their own HTTP server and configure IP/port manually. The new design targets real Chinese internet services, making the simulation more realistic and zero-configuration.

## Constraints (Verified on BPi)

- BPi accesses internet through VIFs associated with DUT (DUT provides gateway)
- Policy routing (`ip rule from <vif_ip> table N` + `ip route default via <gateway> dev <iface> table N`) is required for VIF-specific traffic
- `curl --interface <iface>` works for HTTP/HTTPS via VIF with policy routing
- `ping -I <source_ip>` (IP, NOT interface name) works via VIF with policy routing
- `nslookup <domain> <dns_server>` works via VIF (uses system routing)
- All target sites verified accessible from BPi through VIF

## Simulation Types

### 1. Web Browsing (HTTP)

Simulates user browsing by downloading real web pages from major Chinese sites.

**Command pattern:**
```sh
curl -s -L --interface <iface> -o /dev/null -w "%{http_code}" -m 15 <url>
```

**Built-in URLs:**
| Site | URL | Page Size | Why |
|------|-----|-----------|-----|
| Baidu | http://www.baidu.com | ~2KB | Search engine homepage, ultra-stable |
| Baidu News | http://news.baidu.com | ~67KB | News portal, medium page |
| JD.com | http://www.jd.com | ~192KB | E-commerce, heavy page |
| Zhihu | http://www.zhihu.com | ~46KB | Q&A platform |
| Bilibili | http://www.bilibili.com | ~1KB | Video platform homepage |
| Tmall | http://www.tmall.com | ~109KB | E-commerce, heavy page |
| Taobao | http://www.taobao.com | ~94KB | E-commerce |
| Weibo | http://weibo.com | ~10KB | Social media |

**Success criterion:** HTTP 200

### 2. File Download (HTTP)

Simulates large file downloads from Chinese CDN mirrors.

**Command pattern:**
```sh
curl -s -L --interface <iface> --limit-rate <rate> -o /dev/null -m <timeout> <url>
```

**Built-in URLs:**
| CDN | URL | File Size |
|-----|-----|-----------|
| Tencent Mirror | http://mirrors.tencent.com/ubuntu/ls-lR.gz | ~38MB |
| Huawei Mirror | http://mirrors.huaweicloud.com/ubuntu/ls-lR.gz | ~38MB |
| Aliyun Mirror | http://mirrors.aliyun.com/ubuntu/ls-lR.gz | ~38MB |
| Tsinghua Mirror | http://mirrors.tuna.tsinghua.edu.cn/ubuntu/ls-lR.gz | ~38MB |
| CacheFly | http://cachefly.cachefly.net/10mb.test | 10MB |

**Success criterion:** HTTP 200 or 206 (partial content from range request also counts)

### 3. DNS Query

Simulates DNS resolution requests.

**Command pattern:**
```sh
nslookup <domain> <dns_server> 2>/dev/null
```

**Built-in domains:** baidu.com, qq.com, taobao.com, jd.com, bilibili.com, weibo.com

**Built-in DNS servers:** 223.5.5.5 (Alibaba), 119.29.29.29 (Tencent)

**Success criterion:** Output contains "Non-authoritative answer" or resolved addresses

### 4. Ping

Simulates connection keepalive and latency measurement.

**Command pattern:**
```sh
ping -I <source_ip> -c 1 -W 3 <target>
```

**Built-in targets:** 223.5.5.5 (Alibaba DNS), 119.29.29.29 (Tencent DNS), qq.com

**Success criterion:** 0% packet loss

> **Note:** Must use `-I <source_ip>` (not `-I <iface_name>`), otherwise ICMP routing fails through VIFs.

## Data Models

### SimulationConfig (Revised)

```python
@dataclass
class SimulationConfig:
    duration_minutes: int = 10
    enable_web: bool = True
    enable_download: bool = False
    download_rate_mbps: float = 5.0
    enable_dns: bool = False
    dns_server: str = "223.5.5.5"
    enable_ping: bool = False
    ping_target: str = "223.5.5.5"
    web_interval_sec: int = 10      # seconds between web page loads
    download_interval_sec: int = 5  # seconds between download cycles
    dns_interval_sec: int = 5       # seconds between DNS query batches
    ping_interval_sec: int = 1      # seconds between pings
```

### SimulationResult (New)

```python
@dataclass
class SimulationResult:
    attempts: int = 0
    successes: int = 0
    failures: int = 0

    @property
    def success_rate(self) -> float:
        return (self.successes / self.attempts * 100) if self.attempts > 0 else 0.0

    @property
    def display(self) -> str:
        # "12/15 (80%)" or "—"
        if self.attempts == 0:
            return "—"
        return f"{self.successes}/{self.attempts} ({self.success_rate:.0f}%)"
```

### SimulationStatus (Revised)

```python
@dataclass
class SimulationStatus:
    vif_index: int
    iface: str
    ip: str
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_rate: float = 0.0
    tx_rate: float = 0.0
    active_types: list[str] = field(default_factory=list)
    web_result: SimulationResult = field(default_factory=SimulationResult)
    download_result: SimulationResult = field(default_factory=SimulationResult)
    dns_result: SimulationResult = field(default_factory=SimulationResult)
    ping_result: SimulationResult = field(default_factory=SimulationResult)
```

## Execution Model

Each simulation type runs in a **background loop** per VIF:

```
while running and elapsed < duration:
    1. Pick next target from built-in list (round-robin)
    2. Execute command via SSH
    3. Parse result (success/failure)
    4. Update SimulationResult counters
    5. Sleep for interval
```

Traffic is generated by launching SSH commands with `exec -a bpi_sim_<table_id>` prefix (same as current), using `nohup ... &` for background execution on the BPi.

For **web browsing** and **file download**, each request is a separate `curl` call (not a long-running process). The Python loop on the PC side orchestrates timing and result collection.

For **DNS** and **ping**, each query/ping is also a separate command executed via SSH.

## Policy Routing

Reuses the existing `TrafficGenerator.setup_policy_routing()` logic. Each VIF gets a unique routing table:

```sh
ip rule add from <vif_ip> table <table_id>
ip route add default via <gateway> dev <vif_iface> table <table_id>
```

Gateway is detected via `ip route show default dev <iface>` (existing `get_gateway()` method).

## GUI Changes

### SimulationPanel (Revised)

Replace the current 4 sections (HTTP/DNS/Ping/IPTV) with:

**General config row:** Duration spinbox only

**Web Browsing section:**
- Checkbox to enable
- Interval spinbox (seconds between page loads, default 10)

**File Download section:**
- Checkbox to enable
- Rate limit spinbox (Mbps, default 5.0)
- Interval spinbox (seconds between downloads, default 5)

**DNS section:**
- Checkbox to enable
- DNS server dropdown (223.5.5.5 / 119.29.29.29 / custom)
- Interval spinbox (default 5)

**Ping section:**
- Checkbox to enable
- Target dropdown (223.5.5.5 / 119.29.29.29 / qq.com / custom)
- Interval spinbox (default 1)

**Status table (revised columns):**

| VIF | IP | RX Rate | TX Rate | Web | Download | DNS | Ping |
|-----|-----|---------|---------|-----|----------|-----|------|

The last 4 columns show `SimulationResult.display` format: `12/15 (80%)`

## Removed Features

- `SimulationConfig.http_server` — replaced by built-in URLs
- `SimulationConfig.enable_iptv` / `iptv_group` — removed (not a real-world business scenario)
- `SimulationConfig.bandwidth_mbps` — replaced by `download_rate_mbps` (only for file download)
- `TrafficGenerator._build_http_cmd()` — replaced by new per-type build methods
- `TrafficGenerator._build_iptv_cmd()` — removed
- IPTV-related IGMP proxy configuration — removed

## Retained Features

- Policy routing setup/cleanup (unchanged)
- Traffic stats from `/proc/net/dev` (unchanged)
- `stop_all_traffic()` via `pkill -f bpi_sim_` (unchanged)
- Duration-based auto-stop (unchanged)
- Status polling from MainWindow (unchanged)

## Files to Modify

| File | Change |
|------|--------|
| `simulation/config.py` | Rewrite SimulationConfig, add SimulationResult, revise SimulationStatus |
| `simulation/traffic_gen.py` | Rewrite traffic generation, add per-type result tracking |
| `gui/simulation_panel.py` | Rewrite panel UI with new sections and result columns |
| `gui/main_window.py` | Adapt `_on_start_simulation` to new config/result model |
| `gui/i18n.py` | Add new translation keys, remove IPTV keys |
| `simulation/igmp_config.py` | Delete (IPTV removed) |
| `tests/test_simulation_config.py` | Update tests for new config model |
| `tests/test_traffic_gen.py` | Update tests for new command builders |