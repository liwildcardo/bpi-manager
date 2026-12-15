# GitHub Release 免安装分发 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 裸机 Windows 用户从 GitHub Releases 下载 zip 解压双击即可使用；仓库保持纯源码。

**Architecture:** 重建干净 `.build-venv` 后运行现有 `packaging/build_dist_package.py` 产出 zip；解压冒烟 + icacls 标签校验作验收；README 加下载入口；打 tag `v0.2.0` 推送，Release 上传交用户。

**Tech Stack:** PyInstaller（打包）、PowerShell（构建/校验）、git（tag/推送）。

**Spec:** `docs/superpowers/specs/2026-12-15-release-distribution-design.md`

## Global Constraints

- 二进制不进 git 历史：构建产物留 `dist/`（已 .gitignore）。
- 解压产物必须无 `Mandatory Label\Low Mandatory Level`；exe 冒烟必须 `/api/state` ok + 首页 200。
- 走本机代理 `127.0.0.1:7897` 做 pip 安装；不动全局 git 配置（仓库级 proxy 已有）。
- 版本 `0.2.0`，tag `v0.2.0`；不做 git 提交以外的发布动作（Release 上传由用户完成）。

## Review Focus

1. 解压到**无标签目录**后 exe 是否干净（低标签会以低完整性运行、浏览器打不开）→ Task 2 icacls 断言。
2. zip 内容完整（exe + 使用说明.txt + firmware/setup.sh + curl 闭包 apks）→ Task 2 清单断言。
3. 裸机等价冒烟：解压副本独立启动（不依赖源码树/venv）→ Task 2 独立目录启动探活。
4. README 下载入口指向正确的 Releases URL 且三步说明与实际包名一致 → Task 3。
5. tag 与版本一致性（`v0.2.0` ↔ pyproject `0.2.0`）→ Task 3。

---

### Task 1: 干净构建环境 + 打出分发 zip

**Files:**
- 无源码改动；操作 `.build-venv/`（gitignored）、`dist/`（gitignored）
- Test: 无（构建操作任务，验证并入 Task 2）

**Interfaces:**
- Produces: `dist/` 下的 `bpi-vif-manager-0.2.0.zip`（或流水线等价命名）及其解压根 `bpi-vif-manager/`。

- [ ] **Step 1: 重建 `.build-venv`**（旧 venv 的 python.exe 带 Low 标签）
  `python -m venv .build-venv` → `pip install -r requirements-runtime.txt pyinstaller`（环境变量设 `HTTPS_PROXY=http://127.0.0.1:7897`）。
  Expected: pip 装完无报错；`icacls .build-venv\Scripts\python.exe` 无 Mandatory Label 行。
- [ ] **Step 2: 运行 `packaging/build_dist_package.py`**
  Expected: 5 步全 OK，产出 zip；若报 Low 标签警告或写入失败 → 按 README 用 `build_exe.py --out "$env:USERPROFILE\Desktop"` 树外构建后手动组装（Ruling 记录）。
- [ ] **Step 3: 记录产物路径与体积**

### Task 2: 交付物验收（解压冒烟 + 标签校验）

- [ ] **Step 1: 解压 zip 到全新临时目录**，清单断言：`bpi-vif-manager-web.exe`、`使用说明.txt`、`firmware/setup.sh`、`firmware/curl-8.23.0-r1.apk` 齐全。
- [ ] **Step 2: icacls 校验解压出的 exe 无 `Low Mandatory Level`。**
- [ ] **Step 3: 独立冒烟**：解压目录里启动 `bpi-vif-manager-web.exe --no-browser --port 8801` → `curl /api/state` ok=True、`/` 200 → 杀进程。
- [ ] **Step 4: 生成 Release 说明草稿**（标题 v0.2.0、三步使用、SmartScreen 提示）。

### Task 3: README 下载入口 + 文档入库 + tag

- [ ] **Step 1: README 顶部加「下载与安装」**：Releases URL `https://github.com/liwildcardo/bpi-manager/releases`，三步（下载 zip → 解压 → 双击 exe），注明 SmartScreen"仍要运行"。
- [ ] **Step 2: 提交**（docs 两份 + README）并推送 main。
- [ ] **Step 3: 打 tag `v0.2.0` 并推送**；核对 pyproject 版本一致。
- [ ] **Step 4: 终检**：工作区干净（dist/ 除外）、README URL 可达。
