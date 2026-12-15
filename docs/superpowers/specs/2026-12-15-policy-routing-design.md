# 策略路由根治设计:虚拟客户端独立路由(有线 + 无线)

日期:2026-12-15 · 状态:待批准

## 意图与背景

业务仿真下载"正常跑一段时间后失败"的根因:所有虚拟客户端(`wclN_net`/`vifN_net`,均为 `proto dhcp`)争抢同一条 `default via <gw>`(metric 0,内核只留一条),归属随机漂移;udhcpc 层续租/重绑定会把接口去配置,共享默认路由被删且不保证装回,正在跑的下载因此黑洞、被对端关闭(curl exit 18)。详见《业务仿真失败根因分析.md》。

本设计从根上消除"共享路由":**每个客户端的流量经自己的策略路由表走出自己的虚拟网卡,任何客户端的 DHCP 生命周期都不影响其他客户端**。有线、无线一并修复(无线 VIF 同样会抢路由,能打断有线仿真)。

## 目标 / 非目标 / 反目标

**目标**
- 每客户端独立路由:出/入向同网卡,续租、掉线、重启互不影响。
- 纯 UCI 实现:配置与 `wclN_*`/`vifN_*` 同生命周期(暂存 → commit → 退出清理;删除客户端连带删除其策略路由)。
- 仿真代码零改动:curl 继续 `--interface <IP>` 绑定,由规则命中本客户端表格(设备 spike 已验证 HTTPS 200)。
- 兼容既有客户端:对升级前创建、无策略路由的客户端幂等补齐。

**非目标**
- 仿真加固(`--speed-limit` 快速失败、exit 18 提示映射、断点续传)——另行处理。
- DHCP 换 IP 后的实时自动修复(见"边缘情况";仅在既有检查点幂等补齐)。
- 清理 `ip rule 100: from 192.168.1.10 lookup 100` 历史残留(与本 bug 无关)。

**反目标**
- 不在设备写任何脚本/文件(hotplug 方案否决)。
- 不改 VIF 关联/创建语义,不引入 SSH 自管内核状态。

## 约束

- 设备:ImmortalWrt(6.12 内核 / netifd),curl 8.23;仅通过 ubus/UCI 与 SSH 配置。
- 工具生命周期约定:UCI 暂存 → `apply()` commit+reload → 退出/删除自动清理,配置在清理前跨重启保留。
- netifd UCI schema 已在设备上 spike 验证(2026-12-15):
  - `config rule`:`src <ip>/32` + `lookup <table>` + `priority <p>` → reload 后 `ip rule` 即现;
  - `config route`:`interface '<逻辑接口名>'`(如 `wcl0_net`,**不是网卡名**)+ `target 0.0.0.0/0` + `gateway <gw>` + `table <table>` → 正确绑定对应网卡;
  - 有效性验证:`ip route get <外网IP> from <client_ip>` 指向该客户端网卡;续租自身/他人接口均不破坏表格;销毁节 + reload 干净还原。

## 方案比较(已选定)

| 方案 | 做法 | 取舍 | 结论 |
|---|---|---|---|
| A. 唯一 metric + curl 绑网卡 | 每接口 `metric 1000+N`,仿真改 `--interface wclN!` | 改动最小;但 curl 需 ≥7.85、仿真代码要改、IP 绑定的其他流量仍不对称 | 备选 |
| **B. 纯 UCI 策略路由(选定)** | 每客户端 `config rule` + `config route`(独立表);主表加唯一 `metric` 防覆盖 | 完全 UCI、仿真零改动、销毁即净、续租免疫(spike 已证);rule 需在拿到 DHCP IP 后写入 | **采用** |
| C. hotplug 脚本自愈 | B + 设备端脚本自动补装 | 越过"不落文件"边界,清理复杂 | 否决 |

B 之上叠加廉价加固:每接口 `option metric 1000+N(有线)/2000+N(无线)`,让主路由表也不再互相覆盖(netifd 的 EEXIST 冲突消失),BPi 自身流量(DNS 等)不受任一客户端续租影响。

## 实现要点(已决定)

**UCI schema(每客户端 3+2 节)**
- 既有:`wcl{N}_dev` / `wcl{N}_net` / `wcl{N}_zone`;`vif_{N}`(wifi)/ `vif{N}_net` / `vif{N}_zone_*`。
- 新增(命名跟随现有风格):
  - `wcl{N}_rule` = `rule`:`src '<ip>/32'`、`lookup '<1000+N>'`、`priority '<1000+N>'`;
  - `wcl{N}_rt` = `route`:`interface 'wcl{N}_net'`、`target '0.0.0.0/0'`、`gateway '<租约网关>'`、`table '<1000+N>'`;
  - 无线同构:`vif{N}_rule` / `vif{N}_rt`,表号与优先级 `2000+N`。
- `wcl{N}_net` / `vif{N}_net` 增加 `option metric '<1000+N | 2000+N>'`。

**写入时机**(rule/route 依赖 DHCP 的 IP 与网关):
1. 创建流程**批量收尾时**由幂等 `ensure_policy_routes()` 一次性写入(`run_create_wired`/`run_create_vifs` 流程末尾;VIF 重连后同)——不在每个客户端拿到 IP 的当下写入:`network reload` 本身就是扰动,一批客户端只 reload 一次。批量中途崩溃时新客户端先经主表默认路由出网(metric 已隔离,互不影响),下一次 ensure 检查点补上;
2. 网关来源:`network.interface dump` 中该接口默认路由的 `nexthop`(扩展 `WiredManager`,VIF 同);
3. 幂等补齐 `ensure_policy_routes()`:对所有已发现客户端核对 metric/rule/route(缺失或 src/网关与现租约不符则重建),**仅在有变更时** commit+reload。挂载点:创建完成后、连接成功后的自愈检查、仿真启动前(每次调用廉价,直接覆盖"换 IP 后失配"边缘情况)。

**销毁语义**
- `delete_client` 一并 `uci_delete` `wcl{N}_rule` / `wcl{N}_rt`(无线 `delete_vif` 同理);`cleanup_all` 天然覆盖;
- `config route` 绑定逻辑接口,接口被去配置时 netifd 自动摘除该表路由(rule 指向空表时回退主表,行为优雅)。

**边缘情况(做出的取舍)**
- DHCP 后续更换 IP/网关:旧 rule/route 失配 → 该客户端的流量暂按主表最低 metric 默认路由出网(经非本客户端网卡,但可用;**其他客户端不受影响**),下一次 ensure 检查点自动重建规则恢复对称路径;不做后台监视器。
- 升级前遗留客户端:连接自愈的 ensure 会补齐 metric/rule/route。

## 留给实现者

- 测试布局与用例切分(建议:`test_wired_manager`/`test_wireless_manager` 补 schema 断言与 ensure 幂等用例,ops 层补创建后写入时序用例)。
- ~~`UbusClient.uci_delete` 对不存在节的行为确认(应幂等)~~ **已确认(2026-12-15 真机)**:rpcd 对不存在节返回 `UBUS_STATUS_NOT_FOUND`(ubus 退出 252),`UbusClient.call` 对非零状态抛 `UbusError` —— 因此删除路径由调用方兜底幂等(有线 `delete_client` 与无线 `_remove_vif_sections`/`cleanup_all_vifs` 均逐节 try/except),覆盖"升级前创建的客户端没有 *_rule/*_rt"与"从未拿到租约"两种情形。
- 文档(README「对 BPi 的影响」表)同步一行:虚拟客户端路由为每客户端独立策略路由。

## 实测证据(spike,2026-12-15,设备 192.168.199.1)

- rule 写入即生效:`1005: from 192.168.88.5 lookup 1005`;
- route 用 `interface 'wcl0_net'` 精确绑定:`table 1005 → default via 192.168.88.1 dev wcl0`;
- `ip route get 120.46.2.67 from 192.168.88.5 → dev wcl0`(与修复前的 dev wcl99 对比明确);
- 续租 wcl0 / wcl99 / wcl57 后表格与选路均不变;
- curl `--interface 192.168.88.5` HTTPS HEAD 200(仿真无需改动);
- 删除节 + reload 后 `ip rule`/表格/选路完整还原。
