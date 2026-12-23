# VIFLEET

（原名 BPi VIF Manager）

VIFLEET 是一款多路由器虚拟客户端控制台。它可管理运行 ImmortalWrt 的路由器（如 Banana Pi BPI-R3 Mini 和 CMCC RAX3000Me），批量创建无线和有线虚拟客户端，并提供业务仿真、抓包、实时监控和监控报告。

本工具是纯 Web 应用（中英双语）：本机启动服务并自动打开浏览器，界面为顶栏 + 左侧导航栏（集群总览 / 设备 / 虚拟无线 / 虚拟有线 / 业务仿真 / 监控 / 抓包 / 监控报告 八个页面）+ 设备通道条 + 页面主体 + 底部日志面板。

## 下载与运行（Windows 10/11 x64）

1. 在 [GitHub Releases](https://github.com/liwildcardo/vifleet/releases/latest) 的 Assets 中下载 `bpi-vif-manager-v*.zip` 发行包。
2. **完整解压**后双击 `start.bat`。包内已包含运行时，电脑无需安装 Python、Node 或其他应用依赖。
3. 浏览器自动打开管理界面，默认地址为 `http://127.0.0.1:8765`。如果端口被占用，请以启动日志中的地址为准。

路由器首次接入请参照包内的 `使用说明.txt`。用完后点击左下角的「退出」，管理器会先清理本次创建的临时客户端和相关配置。

运行日志写入 `<工具目录>/logs/app.log`；语言偏好保存在 `<工具目录>/data/config.json`。
设备清单（`data/devices.json`）、监控数据库（`data/monitor.sqlite`）和报告文件（`data/exports/`）
同样保存在工具目录下。

### 常见问题

**双击 `start.bat` 提示「缺少 runtime 目录」？**

解压不完整：请把整个 zip 完整解压后再运行（`start.bat`、`runtime/`、`src/` 须在同一文件夹下），
不要只拷出单个文件。

**浏览器没自动打开？**

稍等几秒重试，或手动访问 `http://127.0.0.1:8765`；仍不行请查看运行日志
`<工具目录>/logs/app.log`（与 `start.bat` 同级的 `logs/` 目录）。

另外两点说明：
- APK 安装为**多选 .apk 文件上传**（依赖须一并选中，详见「功能说明 → 软件包安装」），流程为 SSH 上传 /tmp → 一次 `apk add --no-network`
- 抓包保存路径支持文本输入与「浏览…」弹窗选目录（运行工具的 PC 上的路径），留空默认 `<工具目录>/captures` 并自动创建；输入相对路径时以工具文件夹为基准解析

## 硬件要求

- **BPi 设备**: Banana Pi BPI-R3 Mini（MT7986A + MT7976C, WiFi6）、CMCC RAX3000Me 等 ImmortalWrt aarch64 设备
- **主控 PC**为 Windows 10/11 x64，分发包自带运行时。
- **连接方式**: PC 通过网线连接 BPi 的 LAN 口

## 快速开始

### 1. BPi 首次配置（一次性）

将 `firmware/` 目录下的文件传输到 BPi 并执行：

```bash
scp firmware/*.apk firmware/setup.sh root@192.168.1.1:/tmp/
ssh root@192.168.1.1 "sh /tmp/setup.sh"
```

该脚本会：
- 配置 rpcd 启用 ubus HTTP 端点（`/ubus`）
- 放行 LAN 侧 HTTP 端口（80）
- 离线安装 tcpdump 与 curl（业务仿真下载所需，均从 bundled .apk，无需网络）
- 不修改无线/网络配置

### 2. 连接 BPi

1. 启动应用后，打开左侧 **设备** 页，点击 **＋ 添加路由器**
2. 填写主机 / IP（默认 `192.168.1.1`）、用户名（默认 `root`）和密码（可留空），保存
3. 在顶部设备通道条上点击该设备的 **连接**（离线设备显示 **重试连接**）；
   指示灯变绿、显示「在线 · 未启动」即连接成功

## 功能说明

### 系统信息（设备页 → 设备详情）

- 查看 BPi 型号、系统版本、内核版本
- 实时监控 CPU 负载、内存使用、存储
- 温度监控（CPU、WiFi 2.4G、WiFi 5G）
- 风扇控制（自动/开启/关闭，仅在检测到 PWM 硬件时显示）

### 扫描 & 创建（虚拟无线页）

- 选择 Radio（2.4G 或 5G）扫描周围 AP
- 查看扫描结果（SSID、BSSID、信道、信号、加密方式）
- 选中 AP 后自动匹配加密方式
- 设置密码和创建数量，批量创建 VIF
- 硬件限制自动检测（每个 Radio 最多 19 个 STA）
- 一键删除所有 VIF

#### 可选的 5 GHz 兼容模式

创建 5 GHz 客户端时，连接模式默认为「自动协商」。如果客户端在宽信道下出现严重延迟或获取地址失败，可为这批客户端选用「20 MHz 兼容模式」。兼容模式会降低峰值吞吐量，并为这些客户端启用广播 DHCP。

管理器在创建时通过 SSH 调用固件提供的 `wpa_supplicant` 控制接口。设置只作用于选中的虚拟客户端，无需为每台路由器安装脚本或热插拔钩子。换设备时由管理器按实际射频和接口识别客户端。设备需要支持 SSH、标准 netifd 接口及对应的 supplicant 参数，应用失败会在创建任务中提示。

正常退出时，管理器删除临时无线客户端及其 DHCP、路由和防火墙配置，接口销毁后，运行时的无线设置也随之消失。设备不可达或程序被强制终止时，退出清理可能无法执行，重新连接后可在「虚拟无线」页清除残留客户端。

曾手动安装过旧版兼容模式的设备可移除 `/etc/hotplug.d/net/95-vifleet-sta` 和 `/etc/vifleet-sta.sh`。已有客户端随退出清理或重新创建完成迁移。


### 虚拟有线客户端（虚拟有线页）

- 在 WAN 口（eth1）上通过 macvlan 批量创建虚拟有线客户端，让路由器把 BPi 识别为多台独立有线终端
- 每个客户端使用独立 MAC（随机本地管理地址）并通过独立 DHCP 获取 IP
- 可选 VLAN ID（1–4094）：按 VLAN 打标分流，便于一根 trunk 线对接多台路由器
- 状态表实时显示 MAC/VLAN/IP/状态（online / offline / disconnect，载波 + IP 双源判定）
- 支持单个删除、全部删除、手动刷新与轮询间隔设置
- 虚拟有线/无线客户端均按客户端独立策略路由（DHCP 续租互不影响），单个客户端掉线/续租不会打断其他客户端的业务仿真

### 业务仿真（「业务仿真」页；虚拟无线 / 虚拟有线页内「仿真所选」为同一能力的入口，当前支持"大文件下载"）

- 虚拟有线客户端和虚拟无线客户端**都支持**大文件下载业务仿真，操作方式与进度展示完全一致：
  对勾选的一批（或全部）客户端**并行**发起限速大文件下载，每个下载进程在 BPi 上
  绑定该客户端自己的 IP，流量真实经过被测路由器的对应通道
- 有线与无线两套仿真**各自独立运行**：独立的会话与 `/tmp` 状态/PID 文件、独立的进度表和
  停止按钮，启动/停止其中一边不影响另一边，两类客户端可同时各跑一轮
- 无线客户端只对**已关联、且有 IPv4 地址、且能解析出实际网卡（netdev）**的客户端发起下载；
  不满足条件的（未关联 / 无 IP / 无 netdev）跳过并计入 `skipped`，与有线语义一致
- **单客户端限速**默认 1 Mbps（可调；`curl --limit-rate` 进程级限速）；下载数据直接丢弃
  （/dev/null），不占 BPi 存储；只统计逐客户端的已下载流量与瞬时速度
- **完整下载完单个文件 = 标记"下载成功"**，异常退出 = 失败，可随时一键停止
- 默认下载链接为预设清单第一项（kernel.org 固定文件，约 107MB，限速 1Mbps 下约 14 分钟一轮），预设清单为 128K 限速完整下载实测通过的源，可手动输入任意 URL
- 每类客户端并发上限 200（超出排队，日志可见）；两类同时运行会成倍占用 BPi 的 CPU / 内存 /
  带宽，注意设备负载；下载与统计经 **SSH** 执行，设备需开启 SSH 服务（dropbear）
  并装有 curl——`firmware/` 已附带 curl 及依赖的离线 .apk（OpenWrt 25.12.1 aarch64），
  由 `setup.sh` 一并安装，也可用"软件包安装"页面手动上传安装

### 客户端列表（虚拟无线页 · 虚拟无线客户端面板）

- 查看所有 VIF 的设备、MAC 地址、频段、IP 地址
- 实时状态：online（已关联+有IP）、offline（已关联+无IP）、disconnect（未关联）

### 监控报告（监控报告页）

- 在顶部设备通道条确定作用域，在报告页选择全部、有线或无线客户端。
- 默认「挂载期间（可用历史）」保留最近 30 天的可用证据，但每个客户端只判定最新一次 created 挂载，旧挂载仅作历史证据。「自定义时间段」则判定该周期内全部 created 挂载，使用本地日期控件和 30 分钟 / 1 小时 / 24 小时 / 7 天快捷范围。
- 点击「生成 Markdown 报告」后，页面显示排队和执行状态。成功后显示 DUT 结论、通过/失败/待确认客户端数量及各 DUT 的独立结论，并提供 UTF-8 Markdown 文件的绝对路径，可一键复制；再次生成失败时会保留上一次成功结果。
- 报告先给出 DUT 和客户端的通过、失败或待确认结论，再列出失败原因和判定所需证据。所有纳入判定的客户端都通过，DUT 才通过；没有有效样本或存在待确认客户端时不会误判为通过。
- 默认门槛为：关联且有 IPv4 的在线比例、DUT/WAN/DNS/HTTP 成功率不低于 95%，平均丢包率不高于 5%，采样覆盖率不低于 90% 且至少有 5 个有效样本，测试期间出现明确断开则失败。配置了 HTTP 目标或执行了下载业务时才分别检查 HTTP 和下载；下载须成功、退出码为 0、截止前确认且接口 RX 增量大于 0。
- 报告不逐条展开原始样本，也不输出全量分钟级时间桶。原始采样仍在本机 SQLite 保留 7 天，历史一分钟汇总保留 30 天；缺测、全丢包、实测零、未确认结果和历史证据分别标明。
- 报告只使用接受请求时的设备作用域、显示名和时间范围。设备密码、日志正文、完整下载 URL 及查询参数不会写入报告。旧 CSV 导出接口继续可用。

### 抓包（抓包页）

- 支持 2.4G 和 5G 双频段同时抓包
- 自定义信道和带宽（HT20/HT40+/80MHz/160MHz）
- 抓包数据通过 SSH 管道实时流式传输到 PC 本地（不占用 BPi 磁盘）
- 文件名自动带设备标识与时间戳（`capture_{device6}_{2g,5g}_{ts}.pcap`，`device6` 为设备 ID 前 6 位，如 `capture_dev012_2g_26_08_30_15_42_30.pcap`）
- 实时显示抓包状态（包数、大小）

### 软件包安装（.apk）

设备详情页的「软件包安装」面板可**离线**安装 .apk 软件包（抓包用的 tcpdump、业务仿真用的
curl 等），无需设备联网：

1. 打开 **设备** 页 → 进入目标设备详情 → **软件包安装** 面板
2. 拖入或选择一个或多个 `.apk` 文件（支持多选）
3. 点击 **安装**：工具经 SSH 把文件传到设备 `/tmp`，再执行**一次**
   `apk add --no-network --allow-untrusted <全部文件>`

**要点（依赖与顺序）：**

- **依赖必须一并选中；选择顺序无所谓。** `--no-network` 不访问软件源，缺的依赖只能来自
  同批上传的文件；apk 会在同一次安装事务里自行排序（先依赖、后主包），逐个分批装反而会
  因缺依赖失败。
- 两组常用闭包（基础库 `libc`/`libpthread`/`libgcc1`/`zlib` 系统一般已带）：
  - `curl`（业务仿真）：`curl` + `libcurl4` + `libnghttp2-14` + `libopenssl3` + `zlib` + `ca-bundle`
  - `tcpdump-mini`（抓包）：`tcpdump-mini` + `libpcap1`
  - **最省事：把 `firmware/` 目录下的 `.apk` 全选上传**（本仓库自带的即为上述闭包）
- 选漏依赖时，日志面板会直接点名缺谁：
  「缺少依赖包: xxx。请把这些 .apk 与所选文件一并上传——无需讲究顺序……」，补上对应文件重试即可。
- `.apk` 来源：仓库 `firmware/` 自带（ImmortalWrt aarch64），或在可联网的同版本设备上
  `apk fetch -R <包名>` 抓取完整依赖闭包。
- 架构须与设备一致（本项目设备均为 `aarch64_cortex-a53`、apk-tools 3.x）；成功会显示
  「软件包安装完成。」，失败原因见日志面板。

## 使用流程

```
1. 连接 BPi
2. （可选）查看系统信息
3. 选择 Radio → 扫描
4. 选中目标 AP → 输入密码 → 设置数量 → 创建 VIF
5. 等待 VIF 关联 + DHCP（自动，每步有日志）
6. 同页下方「虚拟无线客户端」面板查看状态
7. （可选）切换到「虚拟有线」页批量创建虚拟有线客户端
8. （可选）切换到「抓包」页进行无线抓包
9. 退出应用时自动清理 BPi 上所有 VIF 和虚拟有线客户端
```

## VIF 创建流程

每个 VIF 按以下顺序创建（串行，逐个完成）：

1. **创建**: 写入 UCI 配置（wireless + network + firewall）
2. **关联**: 等待无线关联（每500ms检测，最长30秒）
3. **DHCP**: 关联成功后重试 DHCP（3次，每次间隔5秒）
4. **日志**: 每步输出到 Log 面板

VIF 三种状态：
- **online**: 无线关联成功 + DHCP 获取到 IP
- **offline**: 无线关联成功 + DHCP 失败
- **disconnect**: 无线关联失败（超时）

## 抓包技术方案

1. BPi 上创建 monitor 模式虚拟接口
2. 设置目标信道和带宽
3. 启动 `tcpdump -i <mon_iface> -w -`，pcap 数据写到 stdout
4. SSH 管道将 stdout 实时传输到 PC 本地文件
5. 停止时终止 SSH 进程，删除 monitor 接口

Monitor 接口自动继承 AP 信道，也可手动指定不同信道（会导致 AP 无线短暂重启）。

## 对 BPi 的影响

| 操作 | 是否永久 | 退出时清理 |
|------|----------|-----------|
| VIF 配置（UCI） | 否（清理前跨重启保留） | 自动清理 |
| 虚拟有线客户端（`wcl_*` UCI） | 否（清理前跨重启保留，与 VIF 同语义） | 自动清理 |
| WAN 抑制（`network.wan`/`wan6` 临时禁用） | 否（可复原，`wcl_meta` 标记记录被禁接口） | 自动恢复（仅恢复被本工具禁用的接口） |
| Monitor 接口（抓包） | 否 | 自动删除 |
| 风扇控制（sysfs） | 重启后恢复 | 未清理（重启自动恢复） |
| 安装软件包（用户主动上传） | — | 退出时不卸载（tcpdump 由 setup.sh 从 bundled .apk 离线预装） |

**工具的自动化流程（连接、扫描、创建、仿真、抓包、退出清理）不会自行在 BPi 上安装任何软件包——只有在「软件包安装」面板主动上传 .apk 时才会安装。退出时自动清理所有 VIF、虚拟有线客户端和抓包接口。工具对系统网络配置的修改都是可复原的临时修改**（例如运行虚拟有线客户端期间临时禁用 `network.wan`/`wan6`，并在 `wcl_meta` 标记节记录被禁接口；删除最后一个客户端、退出清理或下次连接发现无残留时按标记自愈恢复——只恢复被本工具禁用的接口，用户手动禁用的接口保持原状）。注意：`vif_*` / `wcl_*` 与 wan 抑制标记等 UCI 配置**会在 BPi 重启后保留**（与无线 VIF 同语义），直到清理动作执行；正常退出应用即自动执行清理。

## 技术栈

- Python 3.10+
- FastAPI + uvicorn — 本机 Web 服务
- React + antd + TypeScript — Web 界面（`webui/`）
- ubus JSON-RPC — 与 BPi 通信（VIF 管理、系统信息）
- SSH — 系统信息采集、软件包上传安装、抓包流式传输
- tcpdump — BPi 侧无线抓包
- uv — Python 包管理
- ruff / pyright — 代码质量

## 项目结构

```
bpi-vif-manager/
├── src/bpi_vif_manager/
│   ├── models.py               # 数据模型
│   ├── ubus_client.py          # ubus JSON-RPC 客户端
│   ├── wireless_manager.py     # VIF 生命周期管理
│   ├── wired_manager.py        # 虚拟有线客户端 UCI 管理（wan 抑制标记复原）
│   ├── lan_ip.py               # LAN IP 变更
│   ├── simulation.py           # 业务仿真（大文件下载）
│   ├── ssh_utils.py            # SSH/SCP 共享工具
│   ├── policy_routing.py       # 客户端独立策略路由
│   ├── capture/
│   │   └── capture_manager.py  # 抓包管理（monitor 接口 + tcpdump）
│   └── webapp/                 # FastAPI Web 服务（会话/设备/仿真/监控/抓包 + static 前端产物）
├── webui/                      # React + antd 前端源码（构建产物同步到 webapp/static）
├── packaging/                  # 分发 zip 与便携运行时构建脚本
├── firmware/
│   ├── setup.sh                # BPi 首次配置脚本
│   └── *.apk                   # tcpdump/curl 等离线安装包（aarch64）
├── tests/                      # 测试用例（pytest）
├── start.bat                    # Windows 双击启动（调用 runtime/python）
├── pyproject.toml
└── README.md
```

## 测试

```bash
uv run pytest tests/ -v
uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
```

## 打包分发 zip

分发物 = 文件夹 zip（`start.bat` + `runtime/` + `src/` + `firmware/` + `使用说明.txt`），
收件人解压后双击 `start.bat` 即可，无需安装任何环境。构建流程（开发机 / CI）：

```powershell
# 1. 构建前端（需 Node/pnpm；产物 webui/dist）并同步到 webapp/static
cd webui; pnpm install; pnpm build; cd ..
python packaging/sync_frontend.py

# 2. 生成便携运行时 runtime/（下载 embeddable Python + 预装依赖；已存在可跳过）
python packaging/build_portable_runtime.py

# 3. 打包：校验前端同步与前置条件 → 解压冒烟 → dist\bpi-vif-manager-v<版本>.zip
python packaging/build_dist_package.py --version 0.2.1
```

> 说明：2026-12-20 起彻底改为文件夹分发，原 PyInstaller 单文件 exe 模式
>（`build_exe.py` / `bpi-web.spec` / `entry_web.py`）已移除；发版由
> `.github/workflows/release.yml` 自动执行（前端构建与同步、便携运行时、打包）并发布到 Releases。
