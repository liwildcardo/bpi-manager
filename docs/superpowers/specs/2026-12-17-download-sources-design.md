# 仿真下载源清单换血设计(实测可用性清单)

日期:2026-12-17 · 状态:待批准

## 意图与背景

业务仿真的下载源必须满足一个此前未被验证的性质:**在限速慢速(1Mbps/128KB/s)长连接下不被源端切断**。实测发现华为云镜像、微软 Sysinternals CDN 等会在慢速传输中途截断响应(服务器侧 FIN,curl exit 18),导致仿真被误判为"失败"。本设计把内置预设目录从"通用软件下载清单"换血为**纯仿真可用性清单**:只收录在 BPi 真实路径上实测通过的源。

## 目标 / 非目标 / 反目标

**目标**
- 预设目录只含实测通过的源:50–500MB、128K 限速**完整下载**通过、实测速率达到限速值;
- 每条预设带**实测档案**(验证日期、限速参数、结果、字节数),测试门禁按档案校验;
- 仿真默认 URL 换成实测最优源;
- README 同步。

**非目标**
- 仿真加固(断点续传、exit 18 提示映射)——另行处理;
- UI 结构改动(下拉框/表格形态不变);
- 内网自建源方案(使用建议,不进代码)。

**反目标**
- 为凑数保留未验证源;
- 保留 "latest" 类易变 URL(大小漂移,档案失真)。

## 约束

- `downloadPresets.ts` 的条目结构 `{site, name, url, bytes}` 不变,UI 无感;
- 实测数据来自 BPi 真实路径(经被测路由器),2026-12-16/17 三轮:320 秒窗口筛(57 候选)→ 重定向误判复测(16)→ 完整慢速下载终审(19);
- 判定标准(已与用户确认):50–500MB 区间;128K 限速完整下完不被切;实测速率达 128KB/s(龟速源不入,仿真跑不出设定速率)。

## 方案比较(已选定)

| 方案 | 做法 | 取舍 | 结论 |
|---|---|---|---|
| **甲. 实测档案入档(选定)** | `probe-results-3.json` 每条记录扩展 `slow_test` 字段(日期/限速/结果/字节/秒),测试门禁按档案校验 | 多一点记账;清单可信可追溯,源失效可按同法复测 | **采用(我的决定,可否决)** |
| 乙. 只存 status/size | 探测数据不记慢速实测过程 | 省事;数月后无从复核 | 否决 |
| 保 100 条凑数 / 只标注不删 | — | 违背"纯仿真可用性清单"定位 | 否决 |

## 实现要点(已决定)

**清单内容(终审通过 16 条,复测 3 条通过则增补、失败则弃)**

| 站点 | 文件 | 大小 |
|---|---|---|
| cdn.kernel.org | linux-4.19.324 / 5.15.166 / 6.6.69.tar.xz | 107/127/140MB |
| dl-cdn.alpinelinux.org | alpine-standard-3.20.10-x86_64.iso | 203MB |
| archive.mozilla.org | firefox-133.0.tar.bz2 / firefox-128.0esr.tar.bz2 / Thunderbird 128.5.0esr.exe | 89/87/67MB |
| mirrors.aliyun.com | alpine modloop-lts | 147MB |
| mirrors.ustc.edu.cn | alpine modloop-lts | 147MB |
| go.dev | go1.22.9 / go1.23.4.linux-amd64.tar.gz | 69/74MB |
| cdn.azul.com | zulu21.38.21-ca-jdk21.0.5-win_x64.msi | 186MB |
| download.bell-sw.com | bellsoft-jdk21.0.5+11-windows-amd64.msi | 216MB |
| dl.k8s.io | kubectl v1.31.4 | 56MB |
| fastdl.mongodb.org | mongodb-linux-x86_64-ubuntu2204-7.0.14.tgz | 85MB |
| registry.npmmirror.com | electron-v33.2.1-win32-x64.zip | 115MB |

复测中:kernel.org linux-6.12.9、go1.23.4.windows-amd64.zip(瞬时异常嫌疑);sysinternals(99MB 处被切,预期弃)。

**数据文件**:`probe-results-3.json` 每条记录 `{url, status, size, slow_test: {date: "2026-12-16", rate_limit: "128K", result: "PASS_FULL", bytes, seconds}}`。

**测试门禁**(`test_download_presets.py` 重写):数量 ≥15(取代恰好 100);每条预设必须有对应档案且 `slow_test.result == "PASS_FULL"`;URL/文件名唯一;站点数 ≥10;档案 size 与预设 bytes 一致。

**默认 URL**:`SimPanel.tsx` 的 `DEFAULT_URL` → `https://mirrors.aliyun.com/alpine/v3.20/releases/x86_64/netboot-3.20.10/modloop-lts`(147MB/19 分钟一轮,国内商业镜像,实测满分;我的决定,可否决)。

**README**:预设说明改为"实测通过的仿真下载源清单(128K 限速完整下载验证)"。

## 留给实现者

- 测试文件的具体断言写法与 fixture 组织;
- 预设条目的 site/name 展示文案;
- 复测 3 条的最终增删(以复测结果为准)。

## 实测证据(2026-12-16/17,BPi 经被测路由器)

- 窗口筛:57 候选 → 全速通过 13、龟速存活 22、真失败/反爬 22(华为云 429、清华 TUNA 403/拦截页、163 404、krita 56、docker 35 等);
- 完整终审:19 候选 → 16 PASS_FULL(上表)、sysinternals 99MB 处 FAIL_56(源端截断,与华为云同款)、2 条瞬时异常复测中;
- 关键对照:同一文件 modloop-lts 在华为云被切(248s/32.6MB)、在阿里云与 USTC 均完整 147MB——源端行为差异,非路径问题。
