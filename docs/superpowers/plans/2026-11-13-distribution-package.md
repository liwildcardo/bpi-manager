# 分发压缩包 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 产出"解压双击即用"的分发 zip（exe + 使用说明 + firmware/），构建过程检查 exe 的低完整性标签状态。

**Architecture:** 新增 `packaging/build_dist_package.py`：校验前端静态已同步 → 调 `build_exe.py --skip-integrate` 构建（不带 --out，其内置硬门会拒绝树内副本）→ `icacls` 检查暂存 exe 标签（按裁定为**警告**非阻断：zip 不存 NTFS 安全描述符，收包人解压即干净）→ 组装 `bpi-vif-manager/` 一级目录（exe + 内置模板生成的 使用说明.txt + firmware/）→ 压缩输出 `dist/bpi-vif-manager-v<YYYY-MM-DD>.zip`，再由 shell 命令移至 `D:\public\lyf\AI\`。

**Tech Stack:** Python 标准库（subprocess/shutil/zipfile）、现有 `build_exe.py`、icacls。

**Spec:** `docs/superpowers/specs/2026-11-13-distribution-package-design.md`

## Global Constraints

- zip 根目录固定为 `bpi-vif-manager/` 一级（解压不散落）；**默认输出 `dist/bpi-vif-manager-v<YYYY-MM-DD>.zip`**（python 子进程在本沙箱写工作区外会挂起；正常机器可 `--out` 任意路径），产出后由 shell 命令移至 `D:\public\lyf\AI\`
- **标签检查降级为警告**（执行期裁定，见台账）：zip 格式不存储 NTFS 安全描述符，收包人解压得到无标签副本、正常权限运行；Low 标签只影响在本树内直接双击（本地冒烟解压到无标签目录运行）。`build_exe.py` 不带 `--out` 调用（其自身硬门会拒绝树内副本）
- 使用说明.txt 为内置中文模板，必含：三步上手、SmartScreen"更多信息→仍要运行"、firmware/ 配 BPi 流程（scp + setup.sh，含 tcpdump/curl 离线安装）、业务仿真需设备 SSH 与 curl、退出=清理设备残留、常见问题
- 前置检查：`webapp/static/index.html` 与 `webui/dist/index.html` 必须存在且内容一致（不一致提示先 `pnpm build`）
- 不做代码签名；不改产品代码；本仓库非 git：任务收尾=全量 pytest + ruff 检查点

## Review Focus

1. **标签校验被绕过**（校验查错对象/复制后未复核）→ Task 1 `test_label_check_flags_low_and_passes_clean`（含"复制后复核"语义的函数级测试）+ Task 2 实测证据
2. **zip 结构错误**（根目录散落/漏文件）→ Task 1 `test_stage_package_layout`（tmp_path 假源树 → 断言一级目录与三件套）+ Task 3 解压实测
3. **说明文件缺关键章节**（SmartScreen/firmware/SSH 前提）→ Task 1 `test_readme_template_sections`
4. **打包进旧/未同步前端**（静态与 webui/dist 不一致）→ Task 1 `test_static_sync_check`
5. **冒烟不充分**（只查存在不启动）→ Task 3：解压后真实启动 → API/UI/退出码

---

### Task 1: 打包脚本与说明模板（TDD）

**Files:**
- Create: `packaging/build_dist_package.py`
- Test: `tests/test_dist_package.py`

**Interfaces:**
- Consumes: `packaging/build_exe.py`（`integrate_frontend` 不调用；调其 `run_pyinstaller` 语义由 subprocess 复现为直接执行 `python packaging/build_exe.py --skip-integrate`）
- Produces:
  - `has_low_label(icacls_text: str) -> bool`（子串判定）
  - `check_exe_label(exe: Path) -> str | None`（subprocess `icacls`：干净 → None；带 Low 标签或 icacls 异常 → 返回原因字符串，由 main 视为失败）
  - `check_static_sync(static_dir: Path, dist_dir: Path) -> str | None`（index.html 不一致/缺失返回原因，同步返回 None）
  - `README_TEMPLATE: str`（含必含章节的中文模板，含 `{version}` 占位）
  - `write_readme(dest: Path, version: str) -> None`
  - `stage_package(exe: Path, readme_src: Path | None, firmware_dir: Path, stage_root: Path) -> Path`（返回 `stage_root/bpi-vif-manager`；readme 由 write_readme 生成于 stage 内）
  - `make_zip(stage_root: Path, zip_path: Path) -> None`（zipfile，根= bpi-vif-manager/）
  - `main(argv) -> int`（编排 + 打印证据）

- [x] **Step 1: 写失败测试** `tests/test_dist_package.py`：
  `test_label_check_flags_low_and_passes_clean`（"Mandatory Label\Low Mandatory Level" → 返回原因；干净 icacls 文本 → None；icacls 失败 → 返回原因）、
  `test_static_sync_check`（tmp 下两目录 index.html 相同→None；不同→原因；缺失→原因）、
  `test_readme_template_sections`（模板含 "仍要运行"、"setup.sh"、"curl"、"SSH"、"退出" 五关键点）、
  `test_stage_package_layout`（假 exe/firmware 源 + tmp stage → `bpi-vif-manager/` 下含 exe、使用说明.txt、firmware/setup.sh）
- [x] **Step 2: 运行确认失败** `pytest tests/test_dist_package.py -q` → ModuleNotFoundError
- [x] **Step 3: 实现 `packaging/build_dist_package.py`**（按 Interfaces；main 中 build_exe 执行失败即退出非零）
- [x] **Step 4: 运行确认通过** → 4 passed
- [x] **Step 5: 检查点** `pytest tests -q` 全绿 + `ruff check`（脚本与测试）无告警

### Task 2: 产出真实 zip

**Files:** 无源码改动；产物 `dist/bpi-vif-manager-v<日期>.zip` → 移动至 `D:\public\lyf\AI\`

- [x] **Step 1: 运行** `.build-venv\Scripts\python.exe packaging\build_dist_package.py`（输出落 `dist/`）
- [x] **Step 2: 结构核验**：zip 列表根为 `bpi-vif-manager/` 且含 exe、使用说明.txt、firmware/setup.sh 与 .apk；标签行按警告记录（不阻断）
- [x] **Step 3: 移出**：shell 命令 Move-Item 至 `D:\public\lyf\AI\`
- [x] **Step 4: 检查点** 全量 pytest + ruff 仍绿

### Task 3: 解压冒烟验收

- [x] **Step 1: 解压**（shell Expand-Archive）到无标签临时目录（真实 %TEMP%），确认树：exe、使用说明.txt、firmware/*.apk
- [x] **Step 2: 完整性验证**：探测解压出的 exe 进程运行级别应为 Medium（非 Low）——收包人环境的等价证明
- [x] **Step 3: 启动** 解压出的 exe（`--no-browser --port 8851`）→ `/api/state` 200、`/` 含 "BPi VIF Manager"
- [x] **Step 4: 干净退出** `POST /api/shutdown` → exit 0；删除临时目录
- [x] **Step 5: 交付** 回报 zip 路径、体积、校验证据（设计文档验收项逐条勾对）
