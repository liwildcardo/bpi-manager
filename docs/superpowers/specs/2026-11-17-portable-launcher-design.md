# 便携双击启动脚本 设计文档（短）

日期：2026-11-17
状态：待用户确认

## 意图与背景

代码要随包发给**没装过任何环境的新电脑**，收件人双击一个启动脚本即可运行本项目
（明确：不封装 exe，保持"从代码启动"形态）。启动即引导：目标机零 Python、零
依赖、零网络、零管理员权限。

## 目标

- 项目根目录 `启动.bat`：双击 → 直接拉起 `python -m bpi_vif_manager.webapp.launcher`
  （自带开浏览器、端口自增）→ 失败时窗口停住显示中文错误，不闪退
- `runtime/` 目录随代码分发：**嵌入式 Python（便携 zip，免安装免管理员）+ 运行时
  依赖已预装进其 site-packages** —— 双击时**零安装、零等待、完全离线**
- 一条命令可重新生成 runtime（依赖升级时刷新）
- README 增补使用说明

## 非目标 / 反目标

- 不改 exe 打包线（`build_dist_package.py` 的 exe zip 保留原样，但需排除 `runtime/`
  以免包体膨胀——一行 exclude）
- 仅 Windows 10/11 x64（bat 脚本；不做 macOS/Linux）
- 不需要 node/pnpm（前端静态已在 `webapp/static`）
- 不做 pip 运行时引导（依赖在生成期预解压，运行期不出现 pip/get-pip/联网）
- 不做自动更新、不做服务化（关窗口即停，与 launcher 语义一致）

## 约束

- 收件人环境：干净 Win10/11 x64，自带 Edge；**不联网也要能跑**
- 本机 PyPI 直连不可达（历史实证）：wheel 下载走 `mirrors.aliyun.com/pypi`
- 嵌入式 Python 下载：python.org 主源 + npmmirror 备源（本机均已探测可达，10.6MB）
- `python312._pth` 会屏蔽 PYTHONPATH → 必须在 `_pth` 内写入
  `Lib\site-packages` 与 `..\..\src`（相对 runtime/python 到仓库 src）
- bat 编码：UTF-8 无 BOM + 首段 `chcp 65001`（中文提示在两语言系统均可读）

## 方案（用户已选 A）

- **A（选定）便携离线包**：`runtime/` 内嵌 Python + 预装依赖 → 零网络、秒启动；
  代价 +25~60MB 包体，依赖升级需重新生成（一条命令）
- B（弃）在线引导：仓库小但首跑必须联网且镜像可达，违背"开箱即用"
- C（弃）要求对方先装 Python：违背"什么都没装"前提

## 构建方式（我的定夺）

1. `requirements-runtime.txt`：固定运行时三依赖（fastapi/uvicorn[standard]/python-
   multipart，版本取 `.build-venv` 实测可用值）——提交入库
2. `packaging/build_portable_runtime.py`（生成器，开发机运行）：
   - 下载 `python-3.12.x-embed-amd64.zip`（python.org，失败换 npmmirror）→ 解压为
     `runtime/python/`
   - 改写 `python312._pth`：确保含 `Lib\site-packages`、`..\..\src`
   - `pip download -r requirements-runtime.txt -d <tmp> --only-binary=:all:`（阿里云
     镜像）→ **把全部 wheel 解压进 `runtime/python/Lib/site-packages/`**（wheel 即
     zip，纯解压即可导入；无需 pip、无需控制台脚本入口——我们只用 `python -m`）
   - 冒烟自检：`runtime\python\python.exe -c "import fastapi, uvicorn, multipart"`
     与 `import bpi_vif_manager.webapp.app` 必须通过，否则退出非零
3. `启动.bat`（UTF-8 无 BOM）：`chcp 65001` → `cd /d "%~dp0"` → 检查
   `runtime\python\python.exe`（缺失给中文提示：目录必须完整解压）→ 执行
   `runtime\python\python.exe -m bpi_vif_manager.webapp.launcher` → 末尾 `pause`
4. `build_dist_package.py`：**无需改动**——其 `stage_package` 只打包
   exe + 使用说明 + firmware 三件套（既有 `test_stage_package_layout` 钉住），
   本就不含源码与 runtime，不存在包体膨胀
5. README：新增「双击启动（免环境）」小节 + FAQ（关窗口即停服务、目录需整体拷贝）

## 验收

- 生成器一条命令产出 `runtime/`，冒烟自检通过
- **本机模拟收件人**：把整个项目目录复制到无 `.build-venv` 的临时位置（或直接
  重命名 venv 规避干扰），双击 `启动.bat`（命令行等价调用）→ 服务起来、
  `/api/state` 200、UI 正常 → 关窗即停
- 全量 pytest + ruff 不受影响；`build_dist_package.py` 产出的 exe zip 不含 runtime/

## 交给实现者

按上述流程实现生成器与脚本、生成 runtime、完成"干净位置双击"冒烟与回归，
回报验证证据。
