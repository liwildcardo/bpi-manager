# 分发压缩包 设计文档（简短）

日期：2026-11-13
状态：待用户确认

## 意图与背景

软件将分发给他人搭配 BPi 使用。收包人需要"解压 → 双击 → 能用"，不需要查看或修改
源码（用户已确认）。用户最初设想"包里含代码和环境"；经讨论确认环境已内嵌于单文件
exe，源码非需求，选定**方案 A：精简分发包**。

## 目标

- 一个 zip，内含：`bpi-vif-manager-web.exe`（双击即用，自动开浏览器）、
  `使用说明.txt`、`firmware/`（BPi 离线安装包 + setup.sh）
- 构建可重复：一条命令产出 zip；**强制校验 exe 无低完整性标签**（本机 `dist\`
  产物带沙箱 Low 标签会致收包人弹浏览器完整性冲突窗——必须树外输出+校验，
  此为已踩过的坑）
- 使用说明覆盖：三步上手、SmartScreen"更多信息→仍要运行"、SSH/curl 前提、
  退出清理语义、常见问题

## 非目标 / 反目标

- 不附源码、不附 venv（venv 路径写死，解压到他机必坏；嵌入式 Python 方案更脆更大，已否决）
- 不做代码签名（无证书；SmartScreen 处理方式写入说明而非解决）
- 不改产品代码本身（本任务纯打包分发）

## 约束

- 目标机：Windows 10/11 x64，自带 Edge；无需安装任何运行时
- 本机（开发沙箱）打包陷阱：`dist\` 内产物带 Low 标签 → 必须 `--out` 树外 + `icacls` 校验
- 前端静态需已同步（`webui/dist` → `webapp/static`，当前已同步）

## 构建方式（我的定夺）

新增 `packaging/build_dist_package.py`，流程：

1. 确认 `webapp/static` 与 `webui/dist` 一致（不一致则提示先构建前端）
2. `build_exe.py --skip-integrate --out <树外暂存目录>`（如 `%TEMP%` 或项目同级）
3. 校验暂存 exe：`icacls` 输出**不含** `Mandatory Label\Low Mandatory Level`，否则失败退出
4. 组装暂存目录：exe + `使用说明.txt` + `firmware/`（zip 根为 `bpi-vif-manager/` 一级目录，解压不散落）
5. 压缩为 `D:\public\lyf\AI\bpi-vif-manager-v<日期>.zip`，打印体积与校验结果

`使用说明.txt` 由脚本内置模板生成（中文）：双击 exe → 浏览器打开 → 连接栏填 BPi
地址/root/密码 → 使用；首次运行 SmartScreen 提示处理；BPi 首次配置用 firmware/
（scp + setup.sh，含 tcpdump/curl 离线安装）；业务仿真需设备 SSH 开启；退出用页面
右上角「退出」（自动清理设备残留）。

## 验收

- zip 解压到全新临时目录 → 双击 exe → `/api/state` 200、UI 正常、干净退出
- `icacls` 校验通过（无 Low 标签）
- 说明文件与 firmware/ 在位

## 交给实现者

按上述流程实现脚本、产出 zip、完成解压冒烟与标签校验，回报 zip 路径与体积。

## 修订记录（2026-11-13，执行期裁定）

- **标签校验由硬门降级为警告**：zip 格式不存储 NTFS 安全描述符，收包人解压得到
  无标签副本、以正常权限运行——原文"收包人会弹窗"的前提有误；Low 标签仅影响在
  本开发树内直接双击。本地冒烟改为：解压到无标签临时目录并实测进程完整性为 Medium。
- **暂存与 zip 输出改为工作区内**（默认 tempfile + `dist/`）：本开发沙箱中 python
  子进程在工作区外创建目录/写文件会挂起（已实测复现），产出后由 shell 命令移至
  `D:\public\lyf\AI\`；正常开发机不受此限，`--out` 可指定任意位置。
- `build_exe.py` 以不带 `--out` 方式调用（其内置硬门会拒绝树内副本）。
