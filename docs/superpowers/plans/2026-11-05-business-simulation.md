# Business Simulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 BPi VIF Manager 新增「业务仿真」Tab：用户配置 4 类业务（网页/DNS/Ping/IPTV 直播）、按客户端勾选分配，BPi 侧常驻执行器驱动所有虚拟客户端跑流量，GUI 实时显示每台客户端每类业务的健康/速率/延迟。

**Architecture:** 执行走"路线二"：仿真开始时把 POSIX 执行脚本（`runner.sh`/`dump.sh`/`stop.sh`/`sim.conf`）和静态二进制 `sim-helper`（Go：`mcast` 组播收流 + `dns` 严格绑定查询）推到 BPi `/tmp/bpi_sim`，业务循环全部在 BPi 本地跑，每条流写 `flow <client> <biz> k=v...` 计数行；PC 侧 `SimPollWorker` 每 3s 一次 SSH 执行 `dump.sh` 拉全量计数，`StatsTracker` 滚动窗口算健康/速率/延迟；IP 变化自动重绑。一切随停止/退出清理，不留永久改动。

**Tech Stack:** Python 3.10+ / PySide6 / QThread workers / 系统 ssh（`ssh_utils.ssh_exec`、`upload_file`）；Go 1.22+（`GOOS=linux GOARCH=arm64 CGO_ENABLED=0` 静态二进制）；POSIX sh（OpenWrt ash）；pytest / go test / ruff。

**Spec:** `docs/superpowers/specs/2026-11-05-business-simulation-design.md`

## Global Constraints

- 不在 BPi 安装任何系统包；运行物全部进 `/tmp/bpi_sim`，停止/退出即清理（README 承诺）。
- 流量严格按客户端绑定：策略路由 `ip rule from <ip> table N` + 源 IP/接口绑定；DNS 不用 nslookup，走 `sim-helper dns --src`。
- 状态只做实时（2–5s 刷新），不生成任何报告文件。
- 规模目标：50–100 台客户端、≤ ~400 条流；无线 ≤ 19 STA/Radio。
- 仿真运行期间锁定：分配矩阵与客户端创建/删除/编辑全部禁用（提示"仿真进行中"）。
- 用户可见文案全部走 `gui/i18n.py` 的 `tr()`（en/zh 双份词条）。
- 每任务提交前全绿：`uv run pytest tests/ -v`、`uv run ruff check src/ tests/`、`uv run ruff format --check src/ tests/`；Go 侧 `go test ./...`（工作目录 `tools/sim-helper`）。
- 提交信息用仓库现有风格（`feat:` / `fix:` / `docs:` / `refactor:`）。

## Review Focus

1. **BPi 残留**（GUI 崩溃 / SSH 断 / 强杀后重连）：期望 `/tmp/bpi_sim` 与流量进程被自愈清掉 — 测试 `test_stop_removes_remote_dir`（T5）、`test_close_event_stops_running_sim`（T10）。
2. **运行中客户端 IP 变化**（VIF 重连 DHCP 换 IP）：期望检出 → 自动重绑 → 状态短暂"重绑定中"，绝不留旧绑定串道 — 测试 `test_poll_emits_ip_changed`（T9）、`test_restart_client_uses_new_ip`（T5）。
3. **串道**（绑定缺失时流借别的客户端出口；DNS 是历史特例）：期望每条命令都带源 IP/接口 — 测试 `test_policy_commands_bind_source`（T3）、`test_dns_cmd_has_src`（T3）、`TestDNSQueryBindsSourceIP`（T2）。
4. **组播收不到**（macvlan private 模式 / DUT IGMP snooping）：期望 T4 探针先发现；运行中码率 0 必须显示"异常"，不许空转显示正常 — 测试 `test_iptv_zero_rate_is_fail`（T6）。
5. **规模开销**（400 流一轮轮询、GUI 刷新）：期望 dump 一次 SSH 往返、解析 400 行 < 0.5s、只刷状态表 — 测试 `test_parse_many_flows_fast`（T6）。

## File Structure

| 文件 | 职责 |
|------|------|
| `src/bpi_vif_manager/simulation/config.py` | 配置与分配数据模型、默认目标表、频道解析 |
| `src/bpi_vif_manager/simulation/policy.py` | 每客户端策略路由命令构造/清理（全新层） |
| `src/bpi_vif_manager/simulation/helper.py` | `sim-helper` 本地路径解析与命令构造 |
| `src/bpi_vif_manager/simulation/runner.py` | BPi 侧脚本生成、推送、启停、重绑、残留清理 |
| `src/bpi_vif_manager/simulation/stats.py` | 计数解析、滚动窗口、健康/速率/延迟 |
| `src/bpi_vif_manager/gui/simulation_panel.py` | 配置模块 + 分配矩阵 + 状态表 + 开始/停止 |
| `src/bpi_vif_manager/gui/workers.py`（改） | SimStartWorker / SimStopWorker / SimPollWorker |
| `src/bpi_vif_manager/wired_manager.py`（改） | WCL 静态 IP 模式 + 静态池分配 |
| `src/bpi_vif_manager/gui/wired_panel.py`（改） | IP 模式/静态池输入 |
| `src/bpi_vif_manager/gui/main_window.py`（改） | Tab 接线、运行锁、清理链 |
| `src/bpi_vif_manager/gui/i18n.py`（改） | `sim_*` / `wired_ip_*` 词条 |
| `tools/sim-helper/`（新） | Go 源码 + 构建脚本 → 产物 `firmware/sim-helper` |
| `README.md`（改） | 功能说明 + 影响表（/tmp/bpi_sim、sim-helper） |

---

### Task 1: Simulation config models (`simulation/config.py`)

**Files:**
- Create: `src/bpi_vif_manager/simulation/__init__.py`
- Create: `src/bpi_vif_manager/simulation/config.py`
- Test: `tests/test_sim_config.py`

**Interfaces:**
- Produces（后续任务全部依赖，签名固定）:
  - `class BusinessType(str, Enum)`：`WEB="web"`、`DNS="dns"`、`PING="ping"`、`IPTV="iptv"`
  - `@dataclass(frozen=True) ClientRef(name: str, kind: str, iface: str, ip: str)`（`kind` ∈ `"wireless"|"wired"`）
  - `@dataclass WebConfig(enabled: bool=False, urls: list[str], interval_s: float=10.0, timeout_s: float=15.0, retries: int=1)`
  - `@dataclass DnsConfig(enabled: bool=False, domains: list[str], server: str="223.5.5.5", interval_s: float=5.0)`
  - `@dataclass PingConfig(enabled: bool=False, targets: list[str], interval_s: float=1.0, timeout_s: float=3.0)`
  - `@dataclass IptvConfig(enabled: bool=False, channels: list[str], switch_interval_min: float=0.0, target_rate_mbps: float=0.0)`
  - `@dataclass SimulationConfig(web, dns, ping, iptv, assignments: dict[str, set[BusinessType]])`
  - `parse_channel(spec: str) -> tuple[str, str, int]`：`"udp://@239.9.9.9:1234"` → `("udp","239.9.9.9",1234)`；非法抛 `ValueError`
  - `default_assignments(kind: str) -> set[BusinessType]`：`"wireless"` → `{WEB,DNS,PING}`；`"wired"` → `{IPTV}`
  - `DEFAULT_WEB_URLS / DEFAULT_DNS_DOMAINS / DEFAULT_PING_TARGETS: list[str]`（沿用旧内置表：百度/京东/知乎/微博等；baidu.com/qq.com/taobao.com/jd.com；223.5.5.5/119.29.29.29）

- [ ] **Step 1: 写失败测试**（`tests/test_sim_config.py`）

```python
def test_parse_channel():
    assert parse_channel("udp://@239.9.9.9:1234") == ("udp", "239.9.9.9", 1234)
    assert parse_channel("rtp://@239.9.9.9:5004") == ("rtp", "239.9.9.9", 5004)

def test_parse_channel_rejects_garbage():
    with pytest.raises(ValueError):
        parse_channel("http://239.9.9.9:1234")
    with pytest.raises(ValueError):
        parse_channel("udp://@239.9.9.9")

def test_default_assignments():
    assert default_assignments("wired") == {BusinessType.IPTV}
    assert default_assignments("wireless") == {
        BusinessType.WEB, BusinessType.DNS, BusinessType.PING,
    }

def test_config_defaults_are_empty_but_sane():
    cfg = SimulationConfig()
    assert cfg.web.enabled is False and cfg.web.interval_s == 10.0
    assert cfg.dns.server == "223.5.5.5"
    assert cfg.assignments == {}
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_sim_config.py -v`
Expected: FAIL（ModuleNotFoundError / NameError）

- [ ] **Step 3: 实现 `simulation/config.py`**

按 Interfaces 的数据类与函数签名实现；`parse_channel` 用 `^(\w+)://@(\d+\.\d+\.\d+\.\d+):(\d+)$` 校验并在协议非 `udp|rtp` 或组播地址不在 224.0.0.0/4 或端口越界时抛 `ValueError`。

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_sim_config.py -v` → PASS；`uv run pytest tests/ -v` → 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/simulation tests/test_sim_config.py
git commit -m "feat: simulation config models and defaults"
```

---

### Task 2: `sim-helper` Go binary (mcast + dns)

**Files:**
- Create: `tools/sim-helper/go.mod`（module `sim-helper`）、`main.go`、`mcast.go`、`dns.go`、`statsfile.go`
- Create: `tools/sim-helper/mcast_test.go`、`dns_test.go`、`statsfile_test.go`
- Create: `tools/sim-helper/build.sh`、`tools/sim-helper/build.ps1`
- Create（构建产物，提交）: `firmware/sim-helper`

**Interfaces:**
- Produces CLI（runner.py（T5）与 helper.py（T3）按此构造命令）:
  - `sim-helper mcast --iface IFACE --group GROUP --port PORT --proto udp|rtp --stats PATH [--interval 1.0]`
    — 常驻：加组（IP_ADD_MEMBERSHIP，按 ifindex）→ 收包循环；每 `--interval` 秒原子重写 `PATH`（tmp+mv），内容为 `key=value` 行：`bytes` `first_ms` `jitter_ms` `stalls` `running`（`first_ms`=加组到首包毫秒，无首包时 `first_ms=-1`；`jitter_ms`=包间隔标准差；`stalls`=连续 >2s 无包次数）；SIGTERM 退组退出并写 `running=0`。
  - `sim-helper dns --src IP --server SERVER --domain DOMAIN [--timeout-ms 3000]`
    — UDP/53 查询，socket bind 源 IP `IP`；stdout 一行 `rcode=<n> answers=<n> rtt_ms=<f>`；超时 rcode=-1。
- Consumes: 无（独立交付物）。

- [ ] **Step 1: 写失败测试**（纯逻辑函数，不需要真网）

```python
# dns_test.go 对应的 Go 测试（用 go test 表达）
func TestBuildQueryAndParseResponse(t *testing.T) {
    q := buildQuery("baidu.com")
    // 12 字节头 + QNAME + QTYPE A + QCLASS IN
    if len(q) < 17 { t.Fatal("query too short") }
    rcode, answers := parseResponse(makeResponse(q, 2, 0))  // makeResponse 为测试桩
    if rcode != 0 || answers != 2 { t.Fatalf("got rcode=%d answers=%d", rcode, answers) }
}

func TestJitter(t *testing.T) {
    got := interArrivalJitter([]float64{0, 2, 4, 6})   // 间隔恒为 2
    if got != 0 { t.Fatalf("got %v", got) }
}

func TestDNSQueryBindsSourceIP(t *testing.T) {
    addr, err := boundUDPAddr("192.168.31.101")
    if err != nil || addr.IP.String() != "192.168.31.101" {
        t.Fatalf("got %v %v", addr, err)
    }
}
```

```python
# statsfile_test.go
func TestWriteStatsFormat(t *testing.T) {
    p := filepath.Join(t.TempDir(), "s.stats")
    writeStats(p, Stats{Bytes: 10, FirstMs: -1, JitterMs: 0, Stalls: 0, Running: 1})
    b, _ := os.ReadFile(p)
    want := "bytes=10\nfirst_ms=-1\njitter_ms=0.0\nstalls=0\nrunning=1\n"
    if string(b) != want { t.Fatalf("got %q", b) }
}
```

- [ ] **Step 2: 运行确认失败**

Run: `cd tools/sim-helper && go test ./...`（先 `go mod init sim-helper`）
Expected: FAIL（undefined: buildQuery ...）

- [ ] **Step 3: 实现 `tools/sim-helper`**

`main.go` 用标准库 `flag` 分发两个子命令；`dns.go` 实现 `buildQuery(domain string) []byte`、`parseResponse(b []byte) (rcode int, answers int)`、查询循环 bind `net.UDPAddr{IP: srcIP}`；`mcast.go` 实现 `interArrivalJitter(arrivals []float64) float64`（包间隔样本标准差）与收包循环（`net.ListenMulticastUDP` 不够精确——用 `syscall`/`golang.org/x/net/ipv4` 的 `PacketConn.JoinGroup`，若引入依赖则 `go mod tidy` 并提交 `go.sum`）；`statsfile.go` 实现 `writeStats(path string, s Stats) error`（tmp+rename 原子写，格式见 Interfaces）。

- [ ] **Step 4: 构建与测试**

Run: `cd tools/sim-helper && go test ./...` → PASS
Run: `bash tools/sim-helper/build.sh`（内容：`CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -o ../../firmware/sim-helper .`）
Expected: 生成 `firmware/sim-helper`（`file` 显示 aarch64 static）

- [ ] **Step 5:（真机可用时）冒烟**

`upload_file` 传到 BPi `/tmp/sim-helper`，`./sim-helper mcast --iface eth1 --group 239.9.9.9 --port <port> --proto udp --stats /tmp/p.stats` 跑 10s 后 `cat /tmp/p.stats`；再 `dns --src <ip> --server 223.5.5.5 --domain baidu.com` 期望 `rcode=0`。无真机则跳过并在 Task 4 记录。

- [ ] **Step 6: Commit**

```bash
git add tools/sim-helper firmware/sim-helper
git commit -m "feat: sim-helper static binary (mcast receiver + bound DNS queries)"
```

---

### Task 3: Policy routing + helper command builders (`policy.py`, `helper.py`)

**Files:**
- Create: `src/bpi_vif_manager/simulation/policy.py`、`src/bpi_vif_manager/simulation/helper.py`
- Test: `tests/test_sim_policy.py`、`tests/test_sim_helper.py`

**Interfaces:**
- Consumes: 无（命令构造为纯函数）。
- Produces:
  - `policy.py`:
    - `table_id_for(index: int) -> int`（`= 100 + index`）
    - `policy_commands(client_ip: str, iface: str, gateway: str, table_id: int) -> list[str]`（先删同表旧规则再加：`ip rule add from <ip> table <id>`、`ip route replace default via <gw> dev <iface> table <id>`）
    - `cleanup_commands(table_id: int) -> list[str]`
    - `get_gateway_cmd(iface: str) -> str`（`ip -4 route show dev <iface>`，由调用方解析 `default via X`）
    - `needs_policy(businesses: set[BusinessType]) -> bool`（含 WEB/DNS/PING 任一 → True；仅 IPTV → False）
  - `helper.py`:
    - `helper_local_path() -> Path`（`Path(__file__).resolve().parents[2] / "firmware" / "sim-helper"`，缺失抛 `FileNotFoundError`）
    - `mcast_cmd(helper: str, iface: str, group: str, port: int, proto: str, stats_path: str) -> str`
    - `dns_cmd(helper: str, src_ip: str, server: str, domain: str, timeout_ms: int = 3000) -> str`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_sim_policy.py
def test_policy_commands_bind_source():
    cmds = policy_commands("192.168.31.101", "phy0-sta0", "192.168.31.1", 103)
    assert "ip rule add from 192.168.31.101 table 103" in cmds
    assert "ip route replace default via 192.168.31.1 dev phy0-sta0 table 103" in cmds

def test_needs_policy():
    assert needs_policy({BusinessType.WEB}) is True
    assert needs_policy({BusinessType.IPTV}) is False

# tests/test_sim_helper.py
def test_dns_cmd_has_src():
    cmd = dns_cmd("/tmp/bpi_sim/sim-helper", "192.168.31.101", "223.5.5.5", "baidu.com")
    assert "--src 192.168.31.101" in cmd and "baidu.com" in cmd

def test_mcast_cmd_shape():
    cmd = mcast_cmd("/tmp/bpi_sim/sim-helper", "wcl1", "239.9.9.9", 1234, "udp", "/tmp/bpi_sim/stats/WCL-1_iptv.stats")
    assert "--iface wcl1" in cmd and "--group 239.9.9.9" in cmd and "--proto udp" in cmd
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_sim_policy.py tests/test_sim_helper.py -v` FAIL

- [ ] **Step 3: 实现两个模块**（纯命令字符串构造，按 Interfaces 签名）

- [ ] **Step 4: 运行确认通过** → `uv run pytest tests/ -v` 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/simulation/policy.py src/bpi_vif_manager/simulation/helper.py tests/test_sim_policy.py tests/test_sim_helper.py
git commit -m "feat: policy routing and sim-helper command builders"
```

---

### Task 4: 真机探针（gate，环境依赖）

**Files:**
- Modify: `docs/superpowers/specs/2026-11-05-business-simulation-design.md` §8（追加探针结论一段）

**Interfaces:**
- Consumes: `firmware/sim-helper`（T2）。
- Produces: §8 中的探针结论（PASS / FAIL / SKIPPED-无环境），作为后续任务的 go/no-go 依据。

- [ ] **Step 1: 建探针接口并收流**（命令中的 `192.168.1.x` / `239.9.9.9:1234` 换成实际 IPTV 网段与频道）

```bash
ssh root@<bpi> "ip link add link eth1 name probe0 type macvlan mode private && ip link set probe0 up && ip addr add 192.168.1.200/24 dev probe0"
# upload firmware/sim-helper -> /tmp/sim-helper
ssh root@<bpi> "nohup /tmp/sim-helper mcast --iface probe0 --group 239.9.9.9 --port 1234 --proto udp --stats /tmp/probe.stats >/dev/null 2>&1 &"
```

- [ ] **Step 2: 20 秒后读数并对照 tcpdump**

```bash
ssh root@<bpi> "cat /tmp/probe.stats"
ssh root@<bpi> "tcpdump -i eth1 -c 5 udp port 1234 2>&1 | head -8"
```

Expected（PASS）: `bytes>0` 且 tcpdump 看到组播包。Expected（FAIL）: `bytes=0` 且 tcpdump 无包。

- [ ] **Step 3: 清理并记录结论**

```bash
ssh root@<bpi> "pkill -f 'sim-helper mcast'; ip link del probe0; rm -f /tmp/sim-helper /tmp/probe.stats"
```

在设计文档 §8 追加结论：PASS → 继续；FAIL → 停止实现并回报（组播链路问题先重议）；无真机 → 记"未实测"，继续走 mock 路线（T5/T6 纯逻辑测试不受影响）。

- [ ] **Step 4: Commit**

```bash
git add docs/superpowers/specs/2026-11-05-business-simulation-design.md
git commit -m "docs: record IPTV macvlan probe result"
```

---

### Task 5: BPi-side runner manager (`simulation/runner.py`)

**Files:**
- Create: `src/bpi_vif_manager/simulation/runner.py`
- Test: `tests/test_sim_runner.py`

**Interfaces:**
- Consumes: `config.SimulationConfig/ClientRef/BusinessType`（T1）、`policy.policy_commands/table_id_for/needs_policy`（T3）、`helper.helper_local_path/mcast_cmd/dns_cmd`（T3）、`ssh_utils.ssh_exec/upload_file`。
- Produces:
  - `build_sim_conf(cfg: SimulationConfig, clients: list[ClientRef]) -> str` — 每（客户端×业务×适用）一行，字段：`<biz> <client> <iface> <ip> <逗号分隔目标> <参数…>`；参数列：web=`interval_s timeout_s retries`、dns=`server interval_s`、ping=`interval_s timeout_s`、iptv=`switch_interval_min target_rate_mbps`。示例：`iptv WCL-1 wcl1 192.168.1.101 udp://@239.9.9.9:1234,rtp://@239.9.9.9:1235 0 0`
  - `build_scripts(cfg, clients) -> dict[str, str]` — 键 `runner.sh`/`dump.sh`/`stop.sh`/`sim.conf`；`runner.sh` 按 sim.conf 行起循环（web：`curl -s -L --interface <iface> -o /dev/null -w '%{http_code} %{time_total} %{size_download}' -m <timeout> <url>` 成功=HTTP 200；dns/ping 走 `sim-helper dns`/`ping -c 1 -W <t> -I <ip>`；iptv 起 `sim-helper mcast` 常驻；web 的 `retries=N` 表示失败后同目标最多再试 N 次、每次计一次 attempts；iptv 的 `switch_interval_min>0` 时按间隔在频道列表间轮转重启 mcast 进程模拟换台、换台到首包耗时计 `first_ms`），每流写 `<dir>/stats/<client>_<biz>.stats`（键对齐 T2/T6：`attempts successes failures bytes latency_sum_ms first_ms jitter_ms stalls running`）；`dump.sh` 打印 `flow <client> <biz> k=v...` 行；`stop.sh` 按 `<dir>/*.pid` 杀进程并 `rm -rf /tmp/bpi_sim`；`runner.sh` 末尾自带 24h 自杀看门狗。
  - `class SimRunner`:
    - `__init__(self, host: str, username: str)`
    - `deploy(cfg: SimulationConfig, clients: list[ClientRef]) -> None`（生成脚本→`upload_file` 逐个推到 `/tmp/bpi_sim/`，含 `helper_local_path()` 的二进制→`/tmp/bpi_sim/sim-helper`；对 `needs_policy` 的客户端推策略路由命令）
    - `start() -> None`（`nohup sh /tmp/bpi_sim/runner.sh >/dev/null 2>&1 &`）
    - `stop() -> None`（ssh 执行 stop.sh）
    - `has_residue() -> bool`（`test -d /tmp/bpi_sim`）
    - `cleanup_residue() -> None`（stop.sh 不存在则 `pkill -f 'sim-helper|bpi_sim'` + `rm -rf /tmp/bpi_sim`）
    - `restart_client(name: str, new_ip: str) -> None`（杀该客户端 pid → 重配策略路由（新 IP）→ 用新 IP 重启其循环）
    - `dump_stats() -> str`（ssh `sh /tmp/bpi_sim/dump.sh` 返回 stdout）

- [ ] **Step 1: 写失败测试**

```python
def test_build_sim_conf_lines():
    cfg, clients = _fixture_two_clients()  # VIF-0(web) + WCL-1(iptv)
    conf = build_sim_conf(cfg, clients)
    assert "web VIF-0 phy0-sta0 192.168.31.101 http://www.baidu.com 10 15 1" in conf
    assert "iptv WCL-1 wcl1 192.168.1.101 udp://@239.9.9.9:1234 0 0" in conf

def test_build_scripts_shapes():
    scripts = build_scripts(cfg, clients)
    assert "sim-helper mcast" in scripts["runner.sh"]
    assert "rm -rf /tmp/bpi_sim" in scripts["stop.sh"]
    assert "flow " in scripts["dump.sh"]

def test_build_scripts_mentions_all_channels_for_switching():
    cfg.iptv.channels = ["udp://@239.9.9.9:1234", "rtp://@239.9.9.9:5004"]
    cfg.iptv.switch_interval_min = 5.0
    s = build_scripts(cfg, clients)["runner.sh"]
    assert "239.9.9.9:1234" in s and "239.9.9.9:5004" in s

def test_stop_removes_remote_dir(monkeypatch):
    calls = []
    monkeypatch.setattr("bpi_vif_manager.simulation.runner.ssh_exec",
                        lambda h, u, cmd, timeout=15: calls.append(cmd))
    SimRunner("h", "root").stop()
    assert any("stop.sh" in c for c in calls)

def test_restart_client_uses_new_ip(monkeypatch):
    calls = []
    monkeypatch.setattr("bpi_vif_manager.simulation.runner.ssh_exec",
                        lambda h, u, cmd, timeout=15: calls.append(cmd))
    SimRunner("h", "root").restart_client("VIF-0", "192.168.31.202")
    assert any("192.168.31.202" in c for c in calls)
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_sim_runner.py -v` FAIL

- [ ] **Step 3: 实现 `simulation/runner.py`**（签名见 Interfaces；脚本正文用 textwrap 模板生成，测试只断言关键行）

- [ ] **Step 4: 运行确认通过** → `uv run pytest tests/ -v` 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/simulation/runner.py tests/test_sim_runner.py
git commit -m "feat: BPi-side simulation runner deploy/start/stop/rebind"
```

---

### Task 6: Stats parsing and health (`simulation/stats.py`)

**Files:**
- Create: `src/bpi_vif_manager/simulation/stats.py`
- Test: `tests/test_sim_stats.py`

**Interfaces:**
- Consumes: `config.BusinessType`（T1）。
- Produces:
  - `@dataclass FlowStats(attempts=0, successes=0, failures=0, bytes_total=0, latency_sum_ms=0.0, first_ms=-1.0, jitter_ms=0.0, stalls=0)`
  - `HEALTH_OK="ok"; HEALTH_WOBBLE="wobble"; HEALTH_FAIL="fail"; HEALTH_REBIND="rebind"`
  - `@dataclass FlowState(health: str, rate_mbps: float, latency_ms: float, detail: str)`
  - `parse_dump(text: str) -> dict[tuple[str, BusinessType], FlowStats]`（解析 `flow <client> <biz> k=v...` 行）
  - `class StatsTracker(window_s: float = 30.0)`:
    - `update(now: float, snapshot: dict[tuple[str, BusinessType], FlowStats]) -> None`
    - `flow_state(name: str, biz: BusinessType) -> FlowState | None`
    - `mark_rebind(name: str) -> None`（该客户端所有业务 health=`rebind`，直到下一次 `update` 带来新计数后恢复判定）
  - 判定规则（固定值）：请求类（web/dns/ping）窗口 `successes/attempts ≥ 0.9` → OK；`0 < 比率 < 0.9` → WOBBLE；`attempts>0 且 successes==0` → FAIL；`attempts==0` → WOBBLE（detail `"no data"`）。IPTV：窗口 `bytes` 增量为 0 → FAIL；`stalls` 增量 >0 → WOBBLE；否则 OK。速率=`bytes 增量×8/window_s/1e6`；延迟：请求类=窗口 `latency_sum_ms 增量/attempts 增量`，IPTV=`first_ms` 最新值。

- [ ] **Step 1: 写失败测试**

```python
def test_parse_dump_roundtrip():
    text = "flow VIF-0 web attempts=3 successes=2 failures=1 bytes=10240 latency_sum_ms=510 first_ms=-1 jitter_ms=0 stalls=0\n"
    snap = parse_dump(text)
    st = snap[("VIF-0", BusinessType.WEB)]
    assert st.attempts == 3 and st.successes == 2 and st.bytes_total == 10240

def test_health_rules():
    tr = StatsTracker(window_s=30.0)
    tr.update(0.0, {("VIF-0", BusinessType.WEB): FlowStats(attempts=0)})
    assert tr.flow_state("VIF-0", BusinessType.WEB).health == HEALTH_WOBBLE
    tr.update(1.0, {("VIF-0", BusinessType.WEB): FlowStats(attempts=10, successes=10, bytes_total=8_000_000, latency_sum_ms=1000)})
    fs = tr.flow_state("VIF-0", BusinessType.WEB)
    assert fs.health == HEALTH_OK and abs(fs.rate_mbps - 2.13) < 0.1 and abs(fs.latency_ms - 100.0) < 0.1

def test_iptv_zero_rate_is_fail():
    tr = StatsTracker()
    tr.update(0.0, {("WCL-1", BusinessType.IPTV): FlowStats()})
    tr.update(30.0, {("WCL-1", BusinessType.IPTV): FlowStats()})   # bytes 增量 0
    assert tr.flow_state("WCL-1", BusinessType.IPTV).health == HEALTH_FAIL

def test_rebind_state():
    tr = StatsTracker()
    tr.update(0.0, {("VIF-0", BusinessType.PING): FlowStats(attempts=1, successes=1)})
    tr.mark_rebind("VIF-0")
    assert tr.flow_state("VIF-0", BusinessType.PING).health == HEALTH_REBIND

def test_parse_many_flows_fast():
    text = "".join(f"flow C{i} web attempts=1 successes=1 bytes=1 latency_sum_ms=1 first_ms=-1 jitter_ms=0 stalls=0\n" for i in range(400))
    t0 = time.perf_counter()
    parse_dump(text)
    assert time.perf_counter() - t0 < 0.5
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_sim_stats.py -v` FAIL

- [ ] **Step 3: 实现 `simulation/stats.py`**（判定规则照 Interfaces 的固定值；窗口增量=与 30s 前样本之差，实现用双快照或样本队列，任选）

- [ ] **Step 4: 运行确认通过** → `uv run pytest tests/ -v` 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/simulation/stats.py tests/test_sim_stats.py
git commit -m "feat: simulation stats parsing, rolling window, health states"
```

---

### Task 7: Wired client static-IP mode

**Files:**
- Modify: `src/bpi_vif_manager/wired_manager.py`（`create_client` 签名与 UCI 写入、新增 `StaticPoolSpec`/`allocate_static_ips`）
- Modify: `src/bpi_vif_manager/gui/wired_panel.py`（IP 模式下拉 + 静态池输入，`_on_create` 收集）
- Modify: `src/bpi_vif_manager/gui/workers.py`（`CreateWiredClientsWorker` 接收 pool spec 并逐台分配）
- Test: `tests/test_wired_static_ip.py`；同步修正 `tests/test_wired_panel.py`、`tests/test_wired_workers.py` 中受影响的调用签名

**Interfaces:**
- Produces:
  - `@dataclass StaticPoolSpec(start: str, end: str, prefix: int)`（放 `wired_manager.py`）
  - `allocate_static_ips(spec: StaticPoolSpec, count: int) -> list[str]`（顺序分配；池耗尽抛 `ValueError`；`start > end` 抛 `ValueError`）
  - `WiredManager.create_client(index: int, vlan_id: int | None, macaddr: str, ip_mode: str = "dhcp", ip_address: str = "", prefix: int = 24)` — `ip_mode="static"` 时该 wcl 网络节写 `proto 'static'`、`ipaddr`、`netmask`（由 prefix 桃算），否则维持现状 `proto 'dhcp'`。
  - `WiredPanel.create_requested = Signal(int, str, object)`（count, vlan_text, `StaticPoolSpec | None`）
  - `CreateWiredClientsWorker(manager, macs, vlan_id, pool_spec: StaticPoolSpec | None)`：有 pool_spec 时逐台 `ip_mode="static"` + `allocate_static_ips` 的第 i 个地址。
- Consumes: 现有 `WiredManager.create_client` 的 UCI 写入路径与 `apply()`。

- [ ] **Step 1: 写失败测试**

```python
def test_allocate_static_ips():
    spec = StaticPoolSpec("192.168.1.100", "192.168.1.102", 24)
    assert allocate_static_ips(spec, 3) == ["192.168.1.100", "192.168.1.101", "192.168.1.102"]

def test_allocate_exhausted_raises():
    spec = StaticPoolSpec("192.168.1.100", "192.168.1.100", 24)
    with pytest.raises(ValueError):
        allocate_static_ips(spec, 2)

def test_create_client_static_writes_uci(monkeypatch):
    mgr, calls = _fake_wired_manager()   # 复用现有测试的 fake UbusClient 风格
    mgr.create_client(1, None, "02:00:00:00:00:01", ip_mode="static", ip_address="192.168.1.100", prefix=24)
    joined = " ".join(str(c) for c in calls)
    assert "proto" in joined and "static" in joined and "192.168.1.100" in joined
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_wired_static_ip.py -v` FAIL

- [ ] **Step 3: 实现**（签名见 Interfaces；netmask 由 prefix 计算：`255.255.255.0` 形态）

- [ ] **Step 4: 运行确认通过** → `uv run pytest tests/ -v` 全绿（含既有 wired 测试的签名修正）

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/wired_manager.py src/bpi_vif_manager/gui/wired_panel.py src/bpi_vif_manager/gui/workers.py tests/
git commit -m "feat: wired client static-IP pool mode for multicast-only ports"
```

---

### Task 8: Simulation panel (`gui/simulation_panel.py`)

**Files:**
- Create: `src/bpi_vif_manager/gui/simulation_panel.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`（`sim_*` 词条：`tab_sim` `sim_config_group` `sim_matrix_group` `sim_status_group` `sim_start` `sim_stop` `sim_col_client` `sim_biz_web` `sim_biz_dns` `sim_biz_ping` `sim_biz_iptv` `sim_rebinding` `sim_no_data` `sim_locked_hint` `sim_err_no_clients` `sim_err_invalid_channel` `sim_err_no_assignment`）
- Test: `tests/test_simulation_panel.py`

**Interfaces:**
- Consumes: T1 全部模型（含 `parse_channel`、`default_assignments`）；T6 `FlowState`/`HEALTH_*`。
- Produces:
  - `class SimulationPanel(QWidget)`:
    - `start_requested = Signal(object)`（携带 `SimulationConfig`）；`stop_requested = Signal()`
    - `set_clients(clients: list[ClientRef]) -> None`（重建矩阵行；新客户端按 `default_assignments(client.kind)` 预勾）
    - `set_locked(locked: bool) -> None`（锁矩阵、配置控件与开始按钮；解锁恢复）
    - `collect_config() -> SimulationConfig`（读界面；频道经 `parse_channel` 校验，非法/无勾选业务/矩阵全空时抛 `ValueError`）
    - `update_states(states: dict[tuple[str, BusinessType], FlowState]) -> None`（每格显示 `健康/速率/延迟`；颜色：OK 绿、WOBBLE 黄、FAIL 红、REBIND 蓝；未分配业务格显示 "—"）
    - `retranslate_ui() -> None`
  - 实现时固定以下控件名（测试引用）：`_start_btn: QPushButton`（开始按钮）、`_iptv_channels_edit: QPlainTextEdit`（频道列表输入框）。
- Consumed by: T10（MainWindow 接线）。

- [ ] **Step 1: 写失败测试**（用 `qapp` fixture，仿 `tests/test_wired_panel.py` 风格）

```python
def test_matrix_rows_and_collect(qapp):
    p = SimulationPanel()
    p.set_clients([ClientRef("VIF-0", "wireless", "phy0-sta0", "192.168.31.101"),
                   ClientRef("WCL-1", "wired", "wcl1", "192.168.1.101")])
    cfg = p.collect_config()
    assert BusinessType.IPTV in cfg.assignments["WCL-1"]
    assert BusinessType.WEB in cfg.assignments["VIF-0"]

def test_invalid_channel_raises(qapp):
    p = SimulationPanel()
    p.set_clients([ClientRef("WCL-1", "wired", "wcl1", "192.168.1.101")])
    p._iptv_channels_edit.setPlainText("not-a-channel")
    with pytest.raises(ValueError):
        p.collect_config()

def test_locked_disables_start(qapp):
    p = SimulationPanel()
    p.set_locked(True)
    assert not p._start_btn.isEnabled()
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_simulation_panel.py -v` FAIL

- [ ] **Step 3: 实现 `simulation_panel.py`**（布局照设计文档 §5.1 的 ASCII 图：上配置组、中矩阵、开始/停止、下状态表；控件选型自定）

- [ ] **Step 4: 运行确认通过** → `uv run pytest tests/ -v` 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/gui/simulation_panel.py src/bpi_vif_manager/gui/i18n.py tests/test_simulation_panel.py
git commit -m "feat: simulation panel with config, assignment matrix, live status"
```

---

### Task 9: Simulation workers (`SimStartWorker` / `SimStopWorker` / `SimPollWorker`)

**Files:**
- Modify: `src/bpi_vif_manager/gui/workers.py`
- Test: `tests/test_sim_workers.py`

**Interfaces:**
- Consumes: T5 `SimRunner`（duck-typed，测试用 fake runner 记录调用）、T1 模型、T6 `parse_dump`/`StatsTracker`。
- Produces:
  - `class SimStartWorker(QThread)`：`log = Signal(str, str)`；`started = Signal()`；`error = Signal(str)`；`__init__(self, runner, cfg: SimulationConfig, clients: list[ClientRef], parent=None)`；`run()` = `runner.deploy(...)` + `runner.start()`。
  - `class SimStopWorker(QThread)`：`stopped = Signal()`；`error = Signal(str)`；`__init__(self, runner, parent=None)`；`run()` = `runner.stop()`。
  - `class SimPollWorker(QThread)`：`updated = Signal(object)`（`dict[tuple[str, BusinessType], FlowState]`）；`ip_changed = Signal(str, str)`（client name, new ip）；`error = Signal(str)`；`__init__(self, runner, ip_provider: Callable[[], dict[str, str]], interval_s: float = 3.0, parent=None)`（`ip_provider` 返回 `{客户端名: 当前IP}`，由 MainWindow 提供）；`run()` 循环：`parse_dump(runner.dump_stats())` → 内部 `StatsTracker.update(time.monotonic(), snap)` → `updated.emit({..FlowState..})`；比对 ip_provider 与上次快照，变化则 `ip_changed.emit(name, new_ip)`；`stop()` 置退出标志。`mark_rebind(name: str)` 委托内部 tracker。

- [ ] **Step 1: 写失败测试**（fake runner + 直接调用一轮逻辑，仿 `tests/test_wired_workers.py` 的同步测试风格）

```python
# 测试文件内定义 FakeRunner（记录 deploy/start/stop/dump_stats 调用）与同名 fixture
def test_poll_emits_ip_changed(fake_runner, qapp):
    fake_runner.dump_stats.return_value = "flow VIF-0 ping attempts=1 successes=1 bytes=0 latency_sum_ms=10 first_ms=-1 jitter_ms=0 stalls=0\n"
    ips = {"VIF-0": "192.168.31.101"}
    w = SimPollWorker(fake_runner, lambda: dict(ips))
    got = []
    w.ip_changed.connect(lambda n, ip: got.append((n, ip)))
    w._poll_once()                    # 单轮，可测
    ips["VIF-0"] = "192.168.31.202"
    w._poll_once()
    assert got == [("VIF-0", "192.168.31.202")]

def test_start_worker_deploy_and_start(fake_runner, qapp):
    w = SimStartWorker(fake_runner, SimulationConfig(), _two_clients())
    w.run()
    assert fake_runner.deploy.called and fake_runner.start.called
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_sim_workers.py -v` FAIL

- [ ] **Step 3: 实现三个 worker**（循环体拆出 `_poll_once()` 供测试；QThread 语义照现有 worker）

- [ ] **Step 4: 运行确认通过** → `uv run pytest tests/ -v` 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/gui/workers.py tests/test_sim_workers.py
git commit -m "feat: simulation start/stop/poll workers with ip-change detection"
```

---

### Task 10: MainWindow integration, lock, cleanup, i18n, README

**Files:**
- Modify: `src/bpi_vif_manager/gui/main_window.py`（新增 `_sim_panel`/`_sim_runner`/`_sim_running`/`_sim_workers`；Tab 插在"虚拟有线客户端"之后；`_on_sim_start`/`_on_sim_stop`/`_on_sim_states`/`_on_sim_ip_changed`；`closeEvent` 里先停仿真）
- Modify: `src/bpi_vif_manager/gui/scan_panel.py`、`src/bpi_vif_manager/gui/client_panel.py`（补 `set_enabled(enabled: bool)`，与 `WiredPanel.set_enabled` 同语义）
- Modify: `src/bpi_vif_manager/gui/i18n.py`（`sim_in_progress` 等锁提示词条；`wired_ip_mode` `wired_ip_dhcp` `wired_ip_static` `wired_pool_start` `wired_pool_end` `wired_pool_prefix`）
- Modify: `README.md`（功能说明新增「业务仿真」小节；影响表加 `/tmp/bpi_sim` 与 `firmware/sim-helper` 两行；静态 IP 模式一句）
- Test: `tests/test_main_window.py`（追加）

**Interfaces:**
- Consumes: T8 `SimulationPanel`、T9 三个 worker、T5 `SimRunner`、T7 静态池。
- Produces: MainWindow 运行锁语义——`self._sim_running` 为真时 `_on_create_vif`/`_on_delete_vif`/`_on_delete_all_vifs`/`_on_create_wired`/`_on_delete_wired`/`_on_delete_all_wired` 一律早退并 `self._log_panel.append(tr("sim_in_progress"), "WARN")`；面板 `set_enabled(False)`。

- [ ] **Step 1: 写失败测试**

```python
def test_simulation_tab_added(qapp, main_window_with_conn):
    assert main_window_with_conn._sim_panel is not None

def test_client_management_locked_during_sim(qapp, main_window_with_conn):
    w = main_window_with_conn
    w._sim_running = True
    before = w._vif_operation_in_progress
    w._on_create_vif(...)            # 传现有测试同款参数
    assert w._vif_operation_in_progress is before      # 未进入流程
    assert not w._scan_panel.isEnabled() and not w._wired_panel.isEnabled()

def test_close_event_stops_running_sim(qapp, main_window_with_conn, monkeypatch):
    w = main_window_with_conn
    w._sim_running = True
    stopped = []
    monkeypatch.setattr(w._sim_runner, "stop", lambda: stopped.append(True))
    w.closeEvent(_FakeEvent())
    assert stopped
```

- [ ] **Step 2: 运行确认失败** → `uv run pytest tests/test_main_window.py -v` FAIL（新用例）

- [ ] **Step 3: 实现接线与锁**（`_on_sim_start` 收 `SimulationConfig`，从 `_vif_indices`/wired 状态拼 `list[ClientRef]`，起 `SimStartWorker`→成功后起 `SimPollWorker(ip_provider=self._current_client_ips)`；`_on_sim_ip_changed` 调 `runner.restart_client` + `poll_worker.mark_rebind` + 日志）

- [ ] **Step 4: 全量验证**

Run: `uv run pytest tests/ -v`、`uv run ruff check src/ tests/`、`uv run ruff format --check src/ tests/`
Expected: 全绿

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/gui/main_window.py src/bpi_vif_manager/gui/scan_panel.py src/bpi_vif_manager/gui/client_panel.py src/bpi_vif_manager/gui/i18n.py README.md tests/test_main_window.py
git commit -m "feat: wire business simulation tab into main window with run lock and cleanup"
```

---

## 遗留决策（实现者可自定，勿回来问）

- runner.sh 内部循环/计数文件的 shell 细节（键名必须对齐 T6）。
- `sim-helper` 抖动算法细节（包间隔标准差即可）、RTP 头跳过方式。
- 健康窗口/阈值已固定（T6 Interfaces），如需微调改常量并同步测试。
- GUI 控件选型（QTableWidget vs model/view）与矩阵批量手势。
- 静态池前缀字段的具体控件形态。
