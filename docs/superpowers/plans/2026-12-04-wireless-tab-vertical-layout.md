# 虚拟无线客户端页上下堆叠布局 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把「虚拟无线客户端」标签页从左右两栏改为上下堆叠：扫描卡 → 关联/创建卡 → 虚拟客户端卡，三卡各占满整行。

**Architecture:** 产品代码只改 `webui/src/components/WirelessTab.tsx`：两列 grid 改单列 `minmax(0, 1fr)`，JSX 顺序调成 `<ScanPanel />` 在前、`<ClientTable />` 在后——ScanPanel 内部本就是扫描卡在上、关联卡在下，目标顺序自然成立。另给 `webui/scripts/render-smoke.tsx` 加一条渲染顺序断言作为 TDD 的失败测试；按项目惯例构建后把 `webui/dist` 同步到 `src/bpi_vif_manager/webapp/static`，起本地服务目视验证。

**Tech Stack:** React 18 + TypeScript + antd ^5.22.2 + Vite 5；Node/pnpm 构建（本机不在 PATH，用打包运行时）

**Spec:** `docs/superpowers/specs/2026-12-04-wireless-tab-vertical-layout-design.md`（计划从 spec 出发，执行者两份都要读）

## Global Constraints

- 页面顺序固定：**扫描卡 → 关联/创建卡 → 虚拟客户端卡**，上下排列、各占满整行，无任何左右关系。
- 产品代码只许改 `webui/src/components/WirelessTab.tsx` 的布局与其头注释；`ClientTable.tsx` / `ScanPanel.tsx` 除头注释第一行措辞外**零代码改动**。
- 不改 API、i18n、任何功能行为；不改表格固定滚动高度（AP 表 `scroll.y: 300`、客户端表 `scroll.y: 360`）。
- 沿用现有 CSS grid：`gridTemplateColumns: 'minmax(0, 1fr)'`、`gap: 16`、`alignItems: 'start'` 全部保留（最小 diff；单列下 `alignItems` 无实际影响，宽度由 `justify-items: stretch` 默认拉满）。
- 不引入新依赖、新测试框架、新布局机制。
- 顺序断言的字符串必须与 `webui/src/i18n/translations.ts` 的 en 值一致：`scan: 'Scan'`、`associate: 'Associate'`、`virtual_clients: 'Virtual Clients'`（render-smoke 无 localStorage，默认语言 en）。
- 构建/类型检查（cwd = `webui/`）：**必须先把 node 目录注入 PATH**，否则 `tsc`/`vite` 的 shim 报 `'node' is not recognized`（本会话已实测）：
  ```powershell
  $nodeDir = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin"
  $env:PATH = "$nodeDir;" + $env:PATH
  & "$nodeDir\node.exe" "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs" build    # 或 typecheck
  ```
  基线已实测：`typecheck` exit 0、`build` exit 0（chunk >500kB 警告为既有现象，非错误）。
- render-smoke 打包运行（cwd = `webui/`，链路已实测跑通：7 个用例全 OK、exit 0）：
  ```powershell
  $node = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
  $esbuild = "node_modules\.pnpm\@esbuild+win32-x64@0.21.5\node_modules\@esbuild\win32-x64\esbuild.exe"
  & $esbuild scripts/render-smoke.tsx --bundle --platform=node --format=cjs --jsx=automatic --outfile=scripts/render-smoke.cjs
  & $node scripts/render-smoke.cjs
  ```
- 静态同步：构建后把 `webui/dist/*` 覆盖到 `src/bpi_vif_manager\webapp\static\`；`webapp/static/index.html` 必须与 `webui/dist/index.html` 字节一致（`packaging/build_dist_package.py` 会校验）。
- git：`webui/` 与 `src/bpi_vif_manager/webapp/` 整目录目前未入库——**不要** `git add webui/` 或 `webapp/`；仓库还有大量与本任务无关的未提交改动（且可能有其他会话正在改 `App.tsx` 等文件），一律不动，禁止 `git add -A`。本次提交只含 docs 两份文件。
- 目视验证起服务（仓库根目录）：
  ```powershell
  $env:PYTHONPATH = "<仓库根>\src"
  .build-venv\Scripts\python.exe -m bpi_vif_manager.webapp.launcher --no-browser
  ```
  默认端口 8765，占用自增；URL 在 stdout 第一行 `BPi VIF Manager Web running at ...`。

## Review Focus

以下 5 项是 spec 隐含、但没有既有自动化测试覆盖的失败模式：

1. **顺序断言本身失效**（它依赖默认语言 en 与三个标题文案；文案或默认语言一变，断言就成死代码）→ Step 1 把断言字符串与 translations.ts 的 en 值绑定写死；Step 2 以本会话实测的当前布局索引 `Scan@7569 Associate@23213 VirtualClients@350` 兜底（必须 FAIL），Step 4 必须全绿。
2. **改动没进构建 / 静态未同步**（实际被服务的是 `webapp/static`，不是 `webui/dist`）→ Step 7 构建成功 + Step 8 `Compare-Object` 无输出 + Step 9 目检检查 1。
3. **卡片未占满整行或间距异常**（单列下 `alignItems: 'start'` 的实际行为、外层 `gap: 16` 与 ScanPanel 内部 `Space size={16}` 叠加后的观感）→ Step 9 目检检查 2、3。
4. **误改两个子组件的功能代码**（违反 spec 的零代码改动承诺）→ Step 9 检查 4：diff 只含 WirelessTab 布局、三处头注释、render-smoke 断言。
5. **目检看到旧页面**（端口被旧服务进程占用自增，或浏览器缓存）→ Step 9：URL 必须取自本次 stdout，结束后关掉进程。

---

### Task 1: 上下堆叠布局 + 渲染顺序断言

**Files:**
- Test: `webui/scripts/render-smoke.tsx`（现有冒烟脚本，加一条 WirelessTab 顺序断言）
- Modify: `webui/src/components/WirelessTab.tsx`（整文件，23 行）
- Modify: `webui/src/components/ClientTable.tsx:2`（仅头注释第一行）
- Modify: `webui/src/components/ScanPanel.tsx:2`（仅头注释第一行）
- Docs: `docs/superpowers/specs/2026-12-04-wireless-tab-vertical-layout-design.md`、`docs/superpowers/plans/2026-12-04-wireless-tab-vertical-layout.md`

**Interfaces:**
- Consumes: 无（不依赖其他任务）。断言消费 i18n en 文案 `Scan` / `Associate` / `Virtual Clients`（见 Global Constraints）。
- Produces: `WirelessTab` 单列渲染，DOM 顺序为 ScanPanel（扫描卡→关联卡）在前、ClientTable 在后；render-smoke 持有该顺序契约，后续任何人重排布局都会被 Step 2/Step 4 的同款命令拦住。

- [ ] **Step 1: 写失败测试——render-smoke 加顺序断言**

在 `webui/scripts/render-smoke.tsx` 的 `try` 块内、`suspiciously empty` 检查之后插入：

```tsx
    // Layout contract: scan → associate → virtual clients, top to bottom.
    if (name === 'WirelessTab') {
      const scan = html.indexOf('Scan');
      const associate = html.indexOf('Associate');
      const clients = html.indexOf('Virtual Clients');
      if (scan === -1 || associate === -1 || clients === -1 || scan > associate || associate > clients) {
        throw new Error(`card order wrong: Scan@${scan} Associate@${associate} VirtualClients@${clients}`);
      }
    }
```

（`scripts/` 不在 tsconfig `include` 内，tsc 不查它；靠 esbuild 打包执行。）

- [ ] **Step 2: 跑冒烟，确认按预期失败**

Run（cwd = `webui/`）：

```powershell
$node = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
$esbuild = "node_modules\.pnpm\@esbuild+win32-x64@0.21.5\node_modules\@esbuild\win32-x64\esbuild.exe"
& $esbuild scripts/render-smoke.tsx --bundle --platform=node --format=cjs --jsx=automatic --outfile=scripts/render-smoke.cjs
& $node scripts/render-smoke.cjs
```

Expected: `FAIL WirelessTab: Error: card order wrong: Scan@7569 Associate@23213 VirtualClients@350`，其余 6 个用例 OK，exit code 1（索引数字与预期略有出入但仍是 `VirtualClients` 最小 → 照常继续；出现的是别的失败模式 → 停下回报）。

- [ ] **Step 3: 实现布局调换（含本文件头注释）**

把 `webui/src/components/WirelessTab.tsx` 整文件替换为：

```tsx
/**
 * Virtual wireless clients tab: vertical stack — scan & associate
 * panel on top, virtual client list below.
 */

import ClientTable from './ClientTable';
import ScanPanel from './ScanPanel';

export default function WirelessTab() {
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: 16,
        alignItems: 'start',
      }}
    >
      <ScanPanel />
      <ClientTable />
    </div>
  );
}
```

两处实质变化：`gridTemplateColumns` 单列化、`<ScanPanel />` 与 `<ClientTable />` 顺序对调；其余（gap、alignItems、imports）不动。

- [ ] **Step 4: 跑冒烟，确认通过**

同 Step 2 的命令。Expected: `OK WirelessTab` + `All render smoke tests passed.`，exit code 0。

- [ ] **Step 5: 更新另外两个文件的头注释（仅措辞，不改任何代码）**

- `webui/src/components/ClientTable.tsx` 第 2 行：
  - 原：` * Left side of the wireless tab: virtual client status table with`
  - 改：` * Bottom of the wireless tab: virtual client status table with`
- `webui/src/components/ScanPanel.tsx` 第 2 行：
  - 原：` * Right side of the wireless tab: radio selection + scan, sortable AP`
  - 改：` * Top of the wireless tab: radio selection + scan, sortable AP`

其余行一律不动。

- [ ] **Step 6: 类型检查**

Run（cwd = `webui/`，先按 Global Constraints 注入 PATH）：

```powershell
$nodeDir = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin"
$env:PATH = "$nodeDir;" + $env:PATH
& "$nodeDir\node.exe" "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs" typecheck
```

Expected: `tsc --noEmit` 零错误，exit 0。

- [ ] **Step 7: 构建**

同上，把末尾参数换成 `build`。Expected: tsc 零错误 + `vite build` 成功，`webui/dist/index.html` 与 `webui/dist/assets/*.js` 生成（chunk >500kB 警告可忽略）。

- [ ] **Step 8: 同步构建产物到后端静态目录**

Run（仓库根）：

```powershell
Copy-Item -Recurse -Force webui\dist\* src\bpi_vif_manager\webapp\static\
Compare-Object (Get-Content webui\dist\index.html) (Get-Content src\bpi_vif_manager\webapp\static\index.html)
```

Expected: `Compare-Object` 无输出（两文件一致）。

- [ ] **Step 9: 目视验证（Review Focus 2–5）**

启动本地服务（后台运行，保留进程）：

```powershell
$env:PYTHONPATH = "<仓库根>\src"
.build-venv\Scripts\python.exe -m bpi_vif_manager.webapp.launcher --no-browser
```

URL 必须取自**本次** stdout 第一行（默认 `http://127.0.0.1:8765`，占用自增）。打开「虚拟无线客户端」页签，按顺序检查：

1. 三卡自上而下为 扫描 → 关联 → 虚拟客户端，无左右分栏；
2. 每张卡占满内容区整行宽度（无缩窄、无溢出）；
3. 卡间距均匀、观感正常（外层 gap 16 与卡内间距不打架）；
4. 交互照常：选 radio、扫描、单选 AP、勾选客户端、各按钮可点（功能逻辑未动，异常即回归）；
5. 页头、日志区、其他页签未受影响。

subagent 执行时：把 URL 与这 5 条清单回报给主会话，由主会话转交人工确认；人工反馈任何一条不过 → 回到对应 Step 修正并重跑 Step 4–9。全部通过后结束服务进程。

- [ ] **Step 10: 提交文档**

```bash
git add docs/superpowers/specs/2026-12-04-wireless-tab-vertical-layout-design.md docs/superpowers/plans/2026-12-04-wireless-tab-vertical-layout.md
git commit -m "docs: wireless tab vertical stack design and implementation plan"
```

只提交这两份 docs：`webui/` 按仓库现状保持未入库，不纳入本次提交；其余未提交改动一律不动。
