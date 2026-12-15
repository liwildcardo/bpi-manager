# GitHub Release 免安装分发（短设计）

日期：2026-12-15　状态：已批准（用户："直接开始，我直接验收结果"）　范围：分发通道

## 意图与原因

裸机 Windows（刚重装、无 Python/Node/git）用户零安装可用。代码仓无法满足（clone 需 git、运行需 Python），
只能交付免安装分发包。打包流水线已存在（`packaging/build_dist_package.py` → exe + 使用说明.txt + firmware/ 的 zip），
缺的是构建通路、发布通道与下载入口。

## 目标 / 非目标 / 反目标

**目标**
- 修通本地构建：`.build-venv` 的 Python 带 Low Mandatory Level 标签（沙箱残留）导致产物写入/标签问题——
  重建干净 venv（medium），构建输出走 `--out` 树外（README 已述），构建脚本自带 icacls 标签校验。
- 产出 `bpi-vif-manager-<version>.zip` 并自检：解压到干净目录 → 双击等价启动（`--no-browser`）→ `/api/state`
  与首页 200；`icacls` 确认解压产物无低完整性标签。
- 发布通道 = GitHub Releases（tag `v0.2.0`）；README 顶部加「下载」三步入口。
- 发布动作分工（沿用批准设计）：我构建+验证+推送 tag；**Release 网页上传由用户完成**（无 gh CLI；要全程自动化可后装 gh）。

**非目标**：代码签名（SmartScreen 提示"仍要运行"照旧）、自动更新、GitHub Actions 自动发版（用户留作后续）。

**反目标**：二进制不进 git 历史（`dist/` 已在 .gitignore）；仓库保持纯源码。

## 已定的"如何"

- 版本号：`0.2.0`（与 pyproject 一致），tag `v0.2.0`。
- 构建链：重建 `.build-venv`（`python -m venv`）→ `pip install -r requirements-runtime.txt pyinstaller`（走本机代理
  127.0.0.1:7897）→ `packaging/build_dist_package.py` 产出 zip；如 exe 带低标签则改用 `build_exe.py --out <树外>` 再组装。
- 验收（对结果负责）：解压 zip → 启动 exe（--no-browser）→ curl `/api/state` 与 `/` → icacls 标签检查 → 杀进程。
- README：顶部新增「下载与安装」：Releases 链接 + 下载 zip → 解压 → 双击 exe 三步；保留源码运行章节。

## 留给实现者

Release 标题/说明文案（给用户粘贴）、构建日志细节。
