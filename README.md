# VIFLEET

（原名 BPi VIF Manager）

跨平台的多路由器虚拟客户端控制台：管理运行 ImmortalWrt 的路由器（已适配 Banana Pi BPI-R3 Mini、CMCC RAX3000Me 等型号），在每台设备上批量创建无线/有线虚拟客户端（VIF），组成分布式虚拟客户端群，并提供全群业务仿真、抓包、实时监控与统一日志导出。

本工具是纯 Web 应用（中英双语）：本机启动服务并自动打开浏览器，界面为连接栏 + 系统信息 / 虚拟无线客户端 / 虚拟有线客户端 / 抓包 四个标签页 + 日志面板。

## 下载与安装（免安装，裸机可用）

前往 [Releases](https://github.com/liwildcardo/bpi-manager/releases) 下载最新的 `bpi-vif-manager-v*.zip`：

1. 下载 zip，解压到任意普通文件夹
2. 双击 `bpi-vif-manager-web.exe`（内置全部运行时，无需安装 Python/Node）
3. 浏览器自动打开 `http://127.0.0.1:8765`，开始使用

首次运行若 SmartScreen 弹窗，选择「仍要运行」即可。BPi 首次使用请按包内 `使用说明.txt`（或下文「BPi 首次配置」）执行一次设备端配置。

> 发版全自动：推送 `v*` 标签（如 `git tag v0.2.1 && git push --tags`）后，GitHub Actions 自动构建测试并把免安装包发布到 Releases。

## 使用

1. 双击 `bpi-vif-manager-web.exe`（任意普通文件夹；无需安装 Python/Node，单文件 16MB）
2. 默认浏览器自动打开 `http://127.0.0.1:8765`（端口被占自动 +1）
3. 点击右上角 **退出**：自动清理 BPi 上残留的 VIF / 虚拟有线客户端 / WAN 抑制标记后关闭

命令行参数：`--port <n>` 指定端口、`--no-browser` 不自动开浏览器（服务端部署/调试用）。
运行日志写入 `<工具目录>/logs/app.log`；语言偏好保存在 `<工具目录>/data/config.json`。
设备清单（`data/devices.json`）、监控数据库（`data/monitor.sqlite`）和导出日志（`data/exports/`）
同样保存在工具目录下（从源码运行时即项目根目录）；不会写入用户主目录等系统目录。

### 常见问题

**双击 exe 后弹出「Microsoft Edge 未响应，因为现有实例正在以提升的权限运行。是否要用普通权限重启现有实例？」**

这是浏览器单例进程的完整性级别不匹配提示：新启动的进程完整性低于（或高于）正在运行的浏览器
实例，无法把页面请求交给它。对本工具而言，根因曾是**构建产物继承了构建环境的
`Mandatory Label\Low Mandatory Level` 标签**——exe 以 Low 完整性运行时，向正常的（Medium）
Edge 传递打开请求会被 Windows 拦截，于是 Edge 报“现有实例正在以提升的权限运行”（对 Low
进程来说 Medium 确实更高）。

- 已修复：交付的 exe 已在无标签目录（如桌面）中生成，以正常权限运行，不会再弹此框；
- 若自行重新打包：务必用 `packaging\build_exe.py --out "$env:USERPROFILE\Desktop"`
  输出到**项目目录之外**（项目树内的标签无法剥离），脚本会自动检查并提示；
- 其他可能触发同款弹窗的环境问题：浏览器本身被设为“以管理员身份运行”——与本工具无关，
  取消该设置即可；
- 若浏览器仍无法自动打开，程序会弹窗显示访问地址，也可在 `<工具目录>/logs/app.log` 查看。

浏览器环境带来的两点说明：
- APK 安装为**多选 .apk 文件上传**（依赖须一并选中，详见「功能说明 → 软件包安装」），流程为 SSH 上传 /tmp → 一次 `apk add --no-network`
- 抓包保存路径支持文本输入与「浏览…」弹窗选目录（运行 exe 的 PC 上的路径），留空默认 `<工具目录>/captures` 并自动创建；输入相对路径时以工具文件夹为基准解析

## 双击启动（免环境，随代码分发）

适合把**源码目录**直接发给对方的场景：收件人电脑**无需安装 Python/Node，也无需联网**。

1. 确认对方拿到的是**完整项目文件夹**（至少含 `启动.bat`、`runtime/`、`src/` 三者，需整体拷贝）
2. 双击 `启动.bat` → 启动服务并自动打开浏览器（端口被占自动 +1，与 Web 版一致）
3. 关闭命令行窗口即停止服务；**BPi 上的残留清理仍请用页面右上角「退出」**（与直接结束 exe 进程的语义相同）

说明：
- `runtime/` 内置便携版 Python 3.12 与全部运行时依赖，生成期预装——运行期零网络、零安装、零管理员权限
- 刷新/重新生成 runtime（依赖升级时，开发机执行）：`.build-venv\Scripts\python.exe packaging\build_portable_runtime.py`
- 支持参数透传：`启动.bat --no-browser --port 9000`
- 系统要求：Windows 10/11 x64（自带 Edge）

## 硬件要求

- **BPi 设备**: Banana Pi BPI-R3 Mini（MT7986A + MT7976C, WiFi6）
- **主控 PC**: Windows / Linux / macOS，安装 Python 3.10+
- **连接方式**: PC 通过网线连接 BPi 的 LAN 口

## 快速开始

### 1. 主控 PC 部署

```bash
# 克隆项目
git clone git@github.com:liwildcardo/bpi-vif-manager.git
cd bpi-vif-manager

# 安装依赖
uv sync --all-extras

# 启动 Web 服务
uv run bpi-vif-manager-web
```

### 2. BPi 首次配置（一次性）

将 `firmware/` 目录下的文件传输到 BPi 并执行：

```bash
scp firmware/*.apk firmware/setup.sh root@192.168.1.1:/tmp/
ssh root@192.168.1.1 "sh /tmp/setup.sh"
```

该脚本会：
- 配置 rpcd 启用 ubus HTTP 端点（`/ubus`）
- 放行 LAN 侧 HTTP 端口（80）
- 离线安装 tcpdump（从 bundled .apk，无需网络）
- 不修改无线/网络配置

### 3. 连接 BPi

1. 启动应用后，在连接栏输入 BPi 地址（默认 `192.168.1.1`）
2. 输入用户名（默认 `root`）和密码（可留空）
3. 点击 **连接**

## 功能说明

### Tab 1: 系统信息

- 查看 BPi 型号、系统版本、内核版本
- 实时监控 CPU 负载、内存使用、存储
- 温度监控（CPU、WiFi 2.4G、WiFi 5G）
- 风扇控制（自动/开启/关闭，仅在检测到 PWM 硬件时显示）

### Tab 2: 扫描 & 创建

- 选择 Radio（2.4G 或 5G）扫描周围 AP
- 查看扫描结果（SSID、BSSID、信道、信号、加密方式）
- 选中 AP 后自动匹配加密方式
- 设置密码和创建数量，批量创建 VIF
- 硬件限制自动检测（每个 Radio 最多 19 个 STA）
- 一键删除所有 VIF

### Tab 3: 虚拟有线客户端

- 在 WAN 口（eth1）上通过 macvlan 批量创建虚拟有线客户端，让路由器把 BPi 识别为多台独立有线终端
- 每个客户端使用独立 MAC（随机本地管理地址）并通过独立 DHCP 获取 IP
- 可选 VLAN ID（1–4094）：按 VLAN 打标分流，便于一根 trunk 线对接多台路由器
- 状态表实时显示 MAC/VLAN/IP/状态（online / offline / disconnect，载波 + IP 双源判定）
- 支持单个删除、全部删除、手动刷新与轮询间隔设置
- 虚拟有线/无线客户端均按客户端独立策略路由（DHCP 续租互不影响），单个客户端掉线/续租不会打断其他客户端的业务仿真

### 业务仿真（虚拟无线客户端 / 虚拟有线客户端页内模块，当前支持"大文件下载"）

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
- 默认下载链接为阿里云镜像固定文件（147MB，限速 1Mbps 下约 19 分钟一轮），预设清单为 128K 限速完整下载实测通过的源，可手动输入任意 URL
- 每类客户端并发上限 200（超出排队，日志可见）；两类同时运行会成倍占用 BPi 的 CPU / 内存 /
  带宽，注意设备负载；下载与统计经 **SSH** 执行，设备需开启 SSH 服务（dropbear）
  并装有 curl——`firmware/` 已附带 curl 及依赖的离线 .apk（OpenWrt 25.12.1 aarch64），
  由 `setup.sh` 一并安装，也可用"软件包安装"页面手动上传安装

### 客户端列表（Tab 2 左侧面板）

- 查看所有 VIF 的接口名称、MAC 地址、IP 地址
- 实时状态：online（已关联+有IP）、offline（已关联+无IP）、disconnect（未关联）

### Tab 4: 抓包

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
6. 切换到"客户端"标签页查看状态
7. （可选）切换到"虚拟有线客户端"标签页批量创建虚拟有线客户端
8. （可选）切换到"抓包"标签页进行无线抓包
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
| 安装软件包 | — | 不安装（tcpdump 由 setup.sh 从 bundled .apk 离线预装） |

**工具不会在 BPi 上安装任何软件包。退出时自动清理所有 VIF、虚拟有线客户端和抓包接口。工具对系统网络配置的修改都是可复原的临时修改**（例如运行虚拟有线客户端期间临时禁用 `network.wan`/`wan6`，并在 `wcl_meta` 标记节记录被禁接口；删除最后一个客户端、退出清理或下次连接发现无残留时按标记自愈恢复——只恢复被本工具禁用的接口，用户手动禁用的接口保持原状）。注意：`vif_*` / `wcl_*` 与 wan 抑制标记等 UCI 配置**会在 BPi 重启后保留**（与无线 VIF 同语义），直到清理动作执行；正常退出应用即自动执行清理。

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
│   ├── capture/
│   │   └── capture_manager.py  # 抓包管理（monitor 接口 + tcpdump）
│   └── webapp/                 # FastAPI Web 服务（session/app/ops/launcher + static 前端产物）
├── webui/                      # React + antd 前端源码（构建产物同步到 webapp/static）
├── packaging/                  # exe 与发行包构建脚本
├── firmware/
│   ├── setup.sh                # BPi 首次配置脚本
│   └── *.apk                   # tcpdump/curl 等离线安装包（aarch64）
├── tests/                      # 测试用例（pytest）
├── pyproject.toml
└── README.md
```

## 测试

```bash
uv run pytest tests/ -v
uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
```

## 打包 Windows 可执行文件

### 构建 bpi-vif-manager-web.exe

前端 + 后端一体打包（PyInstaller 单文件、无控制台）：

```powershell
# 1. 构建前端（需 Node/pnpm；产物 webui/dist）
cd webui; pnpm install; pnpm build; cd ..

# 2. 集成前端产物并打包 exe（--out 输出到项目目录之外，避免低完整性标签）
.build-venv\Scripts\python packaging\build_exe.py --out "$env:USERPROFILE\Desktop"
```

产物位于 `dist\bpi-vif-manager-web.exe`；带 `--out` 时同时复制到指定目录。**注意**：若项目
树带有 `Mandatory Label\Low Mandatory Level`（沙箱残留），树内构建的 exe 会以低完整性运行
（浏览器打不开、日志写不了），此时请使用 `--out` 输出到项目外的副本。运行时把临时文件解压
到 exe 所在目录的 `_MEI*`（正常退出自动清理），无需管理员、不依赖 %TEMP%，
exe 目录需可写。
- exe 未签名，首次从网络下载后 Windows SmartScreen 可能弹出「已保护你的电脑」，选择「仍要运行」即可。
