# 仿真下载源清单换血 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把内置预设目录换血为"128K 限速完整下载实测通过"的纯仿真可用性清单,默认 URL 换实测最优源,测试门禁按实测档案校验。

**Architecture:** 数据换血(`downloadPresets.ts` 16 条 + `probe-results-3.json` 实测档案)+ 门禁重写(`test_download_presets.py`)+ 默认 URL/README 同步。条目结构 `{site, name, url, bytes}` 不变,UI 无感。

**Tech Stack:** TypeScript 数据文件 / JSON 档案 / pytest。

**Spec:** `docs/superpowers/specs/2026-12-17-download-sources-design.md`

## Global Constraints

- 条目结构 `{site, name, url, bytes}` 不变;UI 组件不改。
- 入选区间 50–500MB(`50_000_000 <= bytes <= 500_000_000`);URL 不得含 "latest"(易变 URL 反目标)。
- 档案记录形状:`{site, url, status, size, slow_test: {date, rate_limit, result, bytes, seconds}}`;`slow_test` 取值:date "2026-12-16"、rate_limit "128K"、result "PASS_FULL"、bytes=文件大小、seconds=终审实测秒数(下表)。
- 测试命令用 `python -m pytest`(本机无 uv)。
- 质量门:`python -m pytest tests/ -q`、`python -m ruff check src/ tests/`、`python -m ruff format --check src/ tests/` 全绿。

## 终审实测数据(2026-12-16,128K 限速完整下载)

| site | name | url | bytes | seconds |
|---|---|---|---|---|
| kernel.org | linux-4.19.324.tar.xz | https://cdn.kernel.org/pub/linux/kernel/v4.x/linux-4.19.324.tar.xz | 106789616 | 814 |
| kernel.org | linux-5.15.166.tar.xz | https://cdn.kernel.org/pub/linux/kernel/v5.x/linux-5.15.166.tar.xz | 126683128 | 966 |
| kernel.org | linux-6.6.69.tar.xz | https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.6.69.tar.xz | 140462484 | 1071 |
| Alpine官网 | alpine-standard-3.20.10-x86_64.iso | https://dl-cdn.alpinelinux.org/alpine/v3.20/releases/x86_64/alpine-standard-3.20.10-x86_64.iso | 203423744 | 1551 |
| Mozilla归档 | firefox-133.0.tar.bz2 | https://archive.mozilla.org/pub/firefox/releases/133.0/linux-x86_64/en-US/firefox-133.0.tar.bz2 | 89436257 | 682 |
| Mozilla归档 | firefox-128.0esr.tar.bz2 | https://archive.mozilla.org/pub/firefox/releases/128.0esr/linux-x86_64/en-US/firefox-128.0esr.tar.bz2 | 86549393 | 660 |
| Mozilla归档 | Thunderbird Setup 128.5.0esr.exe | https://archive.mozilla.org/pub/thunderbird/releases/128.5.0esr/win64/en-US/Thunderbird%20Setup%20128.5.0esr.exe | 66536512 | 508 |
| 阿里云镜像 | modloop-lts | https://mirrors.aliyun.com/alpine/v3.20/releases/x86_64/netboot-3.20.10/modloop-lts | 146665472 | 1118 |
| 中科大镜像 | modloop-lts | https://mirrors.ustc.edu.cn/alpine/v3.20/releases/x86_64/netboot-3.20.10/modloop-lts | 146665472 | 1119 |
| Go官网 | go1.22.9.linux-amd64.tar.gz | https://go.dev/dl/go1.22.9.linux-amd64.tar.gz | 68990595 | 527 |
| Go官网 | go1.23.4.linux-amd64.tar.gz | https://go.dev/dl/go1.23.4.linux-amd64.tar.gz | 73645095 | 563 |
| Azul Zulu | zulu21.38.21-ca-jdk21.0.5-win_x64.msi | https://cdn.azul.com/zulu/bin/zulu21.38.21-ca-jdk21.0.5-win_x64.msi | 185769984 | 1439 |
| BellSoft JDK | bellsoft-jdk21.0.5+11-windows-amd64.msi | https://download.bell-sw.com/java/21.0.5+11/bellsoft-jdk21.0.5+11-windows-amd64.msi | 215699456 | 1868 |
| Kubernetes | kubectl | https://dl.k8s.io/release/v1.31.4/bin/linux/amd64/kubectl | 56381592 | 430 |
| MongoDB | mongodb-linux-x86_64-ubuntu2204-7.0.14.tgz | https://fastdl.mongodb.org/linux/mongodb-linux-x86_64-ubuntu2204-7.0.14.tgz | 84712210 | 877 |
| npmmirror二进制 | electron-v33.2.1-win32-x64.zip | https://registry.npmmirror.com/-/binary/electron/33.2.1/electron-v33.2.1-win32-x64.zip | 115019899 | 878 |

复测增删(以复测结果为准):kernel.org linux-6.12.9(147988468)与 go1.23.4.windows-amd64.zip(77398535)复测 PASS_FULL 则按同格式增补;sysinternals 预期弃。

## Review Focus

- 档案与清单一一对应:新增预设忘写档案必须红。→ Task 1 `test_every_entry_has_passing_slow_test`。
- 默认 URL 必须在清单内(否则默认指向未验证源)。→ Task 3 `test_default_url_is_in_catalog`。
- "latest" 易变 URL 不得混入。→ Task 1 `test_no_latest_urls`。
- 大小区间边界(50MB/500MB)。→ Task 1 `test_sizes_are_reasonable`。
- 复测增删后数量下限仍满足(≥15)。→ Task 1 `test_entry_count_floor`。

---

### Task 1: 门禁重写(RED)+ 数据换血(GREEN)

**Files:**
- Modify: `tests/test_download_presets.py`(整体重写断言)
- Modify: `webui/src/data/downloadPresets.ts`(整表换血)
- Modify: `probe-results-3.json`(重写为实测档案)

**Interfaces:**
- Consumes: 现有 `load_presets()`(ENTRY_RE 解析,保留)。
- Produces: 新门禁函数名(后续任务引用):`test_entry_count_floor`、`test_all_entries_are_distinct_files`、`test_sizes_are_reasonable`、`test_site_diversity_floor`、`test_every_entry_has_passing_slow_test`、`test_no_latest_urls`。

- [ ] **Step 1: 重写失败测试** `tests/test_download_presets.py`(保留 `load_presets` 与 `ENTRY_RE`):

```python
def test_entry_count_floor():            # len(load_presets()) >= 15
def test_all_entries_are_distinct_files():  # 保留原实现(basename 去重)
def test_sizes_are_reasonable():         # 50_000_000 <= p["bytes"] <= 500_000_000
def test_site_diversity_floor():         # len({p["site"]}) >= 10
def test_every_entry_has_passing_slow_test():
    # probes = {r["url"]: r for r in json.loads(PROBE_JSON.read_text(encoding="utf-8"))}
    # 每条预设: rec 存在; rec["slow_test"]["result"] == "PASS_FULL";
    # rec["slow_test"]["rate_limit"] == "128K"; rec["size"] == p["bytes"]
def test_no_latest_urls():               # 每条预设 URL 不含 "latest"(大小写不敏感)
```

- [ ] **Step 2: 运行确认失败** `python -m pytest tests/test_download_presets.py -q` → FAIL(旧数据:大小区间、slow_test 缺失、latest 均不满足)
- [ ] **Step 3: 数据换血** `downloadPresets.ts` 整表替换为"终审实测数据"表的 16 条(格式与现文件一致:`{"site": "...", "name": "...", "url": "...", "bytes": N},`);`probe-results-3.json` 重写为 16 条档案(形状见 Global Constraints,seconds 取表值)。复测增删:复测 PASS_FULL 的条目按同格式增补进两文件。
- [ ] **Step 4: 运行确认通过** `python -m pytest tests/test_download_presets.py -q` → PASS
- [ ] **Step 5: Commit** `git add tests/test_download_presets.py webui/src/data/downloadPresets.ts probe-results-3.json && git commit -m "feat(presets): verified slow-download source catalog with audit archive"`

### Task 2: 默认 URL + README + 全量验证

**Files:**
- Modify: `webui/src/components/SimPanel.tsx:38`(DEFAULT_URL)
- Modify: `README.md`(Tab 3 预设说明行)
- Test: `tests/test_download_presets.py`(追加默认 URL 断言)

**Interfaces:**
- Consumes: Task 1 的 `load_presets()`。
- Produces: 无。

- [ ] **Step 1: 写失败测试** 追加:

```python
def test_default_url_is_in_catalog():
    text = (ROOT / "webui" / "src" / "components" / "SimPanel.tsx").read_text(encoding="utf-8")
    m = re.search(r"DEFAULT_URL\s*=\s*\n?\s*'([^']+)'", text)
    assert m, "DEFAULT_URL not found"
    urls = {p["url"] for p in load_presets()}
    assert m.group(1) in urls, f"default URL not in verified catalog: {m.group(1)}"
```

- [ ] **Step 2: 运行确认失败** `python -m pytest tests/test_download_presets.py::test_default_url_is_in_catalog -q` → FAIL(现默认是华为云 initramfs-lts,不在新清单)
- [ ] **Step 3: 实现** `SimPanel.tsx` 的 `DEFAULT_URL` 改为 `'https://mirrors.aliyun.com/alpine/v3.20/releases/x86_64/netboot-3.20.10/modloop-lts'`;README 中"默认下载链接为华为云镜像固定文件(24.8MB,限速 1Mbps 下约 3.3 分钟一轮)"一句改为"默认下载链接为阿里云镜像固定文件(147MB,限速 1Mbps 下约 19 分钟一轮),预设清单为 128K 限速完整下载实测通过的源"。
- [ ] **Step 4: 运行确认通过** `python -m pytest tests/test_download_presets.py -q` → PASS
- [ ] **Step 5: 全量验证** `python -m pytest tests/ -q`、`python -m ruff check src/ tests/`、`python -m ruff format --check src/ tests/` → 全绿
- [ ] **Step 6: Commit** `git add webui/src/components/SimPanel.tsx README.md tests/test_download_presets.py && git commit -m "feat(sim): default download URL from verified catalog"`
