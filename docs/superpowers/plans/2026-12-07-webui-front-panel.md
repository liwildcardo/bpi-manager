# Web UI「设备前面板」重设计 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `webui/` 从默认 antd 后台外观重设计为"设备前面板"：蓝钢灰暗色 + 琥珀强调、左侧固定前面板侧栏（连接/仪表/导航）、控制台日志纸带、IBM Plex 本地字体，功能与文案语义零改动。

**Architecture:** 新增设计层（`theme.ts` antd 令牌 + `styles.css` 全局样式 + 本地字体），新增 `Panel` / `StatusChip` / `SideRail` 三个展示组件替换 antd Card/Tag/HeaderBar；`App.tsx` 改为 `侧栏 + 主区 + 控制台` 三段骨架并自管标签页（懒挂载、挂载后保留，保持 antd Tabs 原语义）；`system-info` 轮询从 SystemTab 提升到 AppContext 供侧栏仪表与 SystemTab 共用；最后用零依赖的 CDP 截图工具（Edge + Node 24 内置 WebSocket + Fetch 拦截注入夹具）完成五态验收，**不连接真机**。

**Tech Stack:** React 18 + TypeScript + antd ^5.22.2（`theme.darkAlgorithm`）+ Vite 5；IBM Plex Sans/Mono woff2（本地打包）；Node 24 内置 WebSocket/fetch 做 CDP 截图，零新依赖。

**Spec:** `docs/superpowers/specs/2026-12-07-webui-front-panel-design.md`（计划从 spec 出发，执行者两份都要读）

## Global Constraints

**工具链（本机不在 PATH，全部用打包运行时；cwd 见各步）**
```powershell
$nodeDir = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin"
$env:PATH = "$nodeDir;" + $env:PATH
# 构建/类型检查（cwd = webui/）：
& "$nodeDir\node.exe" "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs" build   # 或 typecheck
# render-smoke（cwd = webui/）：
$esbuild = "node_modules\.pnpm\@esbuild+win32-x64@0.21.5\node_modules\@esbuild\win32-x64\esbuild.exe"
& $esbuild scripts/render-smoke.tsx --bundle --platform=node --format=cjs --jsx=automatic --outfile=scripts/render-smoke.cjs
& "$nodeDir\node.exe" scripts/render-smoke.cjs
# 静态同步（cwd = 仓库根）：
Copy-Item -Recurse -Force webui\dist\* src\bpi_vif_manager\webapp\static\
Compare-Object (Get-Content webui\dist\index.html) (Get-Content src\bpi_vif_manager\webapp\static\index.html)   # 必须无输出
```
以上命令链全部在本会话/前次计划中实测通过（build、typecheck、smoke 7 用例 exit 0）。`build` 的 chunk >500kB 警告是既有现象，非错误。

**服务**：`http://127.0.0.1:8765` 已在运行、从 `webapp/static` 读盘，同步后无需重启；用 `Invoke-WebRequest http://127.0.0.1:8765/api/state` 探活，若已停：
```powershell
$env:PYTHONPATH = "<仓库根>\src"
.build-venv\Scripts\python.exe -m bpi_vif_manager.webapp.launcher --no-browser
```
URL 以本次 stdout 第一行为准（8765 被占自增）。

**git：一次提交都不做**（spec §2）。不 `git add`、不 `git commit`、不动工作区里其他未提交改动，禁止 `git add -A`。

**依赖**：零新依赖——字体是静态文件（构建期下载一次），截图工具只用 Node 24 内置 `WebSocket`/`fetch`/`child_process`，不引测试框架、不引图标包（沿用 `@ant-design/icons`）。

**设计令牌（spec §5，精确值）**
- 色：`app #131A21` / `panel #1A232C` / `raised #212C37` / `line #2B3844` / `lineStrong #3A4855` / `text #DBE3EB` / `dim #93A1AF` / `amber #F5A524`（唯一强调色）/ `ok #4FC08D` / `warn #E9A13B` / `bad #E46A6A`。
- 字体：`'IBM Plex Sans'` 400/500/600（UI）、`'IBM Plex Mono'` 400/500（数据/日志），中文回落 `"PingFang SC","Microsoft YaHei","Noto Sans CJK SC"`；`font-display: swap`。
- 字号阶 11/12/13/16/20/28（antd `fontSize: 13`、`controlHeight: 32`、`borderRadius: 4`）。
- 圆角一律 4px、**无投影**（LED 光晕除外）；标签句首大写、次级色，不用全大写/eyebrow。

**字体下载（构建期，已实测全部 200）→ 落到 `webui/src/assets/fonts/`（经 Vite 打包，CSS url 相对化，任意挂载路径可用；spec §7 写的 `public/fonts/` 按此修正）**
```
https://cdn.jsdelivr.net/npm/@fontsource/ibm-plex-sans@5.1.0/files/ibm-plex-sans-latin-{400,500,600}-normal.woff2
https://cdn.jsdelivr.net/npm/@fontsource/ibm-plex-mono@5.1.0/files/ibm-plex-mono-latin-{400,500}-normal.woff2
https://cdn.jsdelivr.net/npm/@fontsource/ibm-plex-sans@5.1.0/LICENSE   → OFL.txt
```

**i18n：只新增 3 个 key（中英必须成对），不改任何既有文案**
```
connect_hint:   en 'Enter the device address and connect.'   zh '填写设备地址后点击连接。'
empty_scan:     en 'No results yet. Pick a radio and start a scan.'  zh '暂无结果，选择 Radio 后开始扫描。'
empty_clients:  en 'No wireless clients yet. Scan and create one.'    zh '还没有无线客户端，扫描后创建一个。'
```

**功能不变量**：连接/断开/退出逻辑（host 记忆、message 文案）从 HeaderBar **原样迁移**；表格 `scroll.y`（AP 300 / 客户端 360）保留；所有 API 调用、轮询间隔、CSV 导出、双击停止抓包等行为不动；WirelessTab 的 Scan → Associate → Virtual Clients 顺序断言继续有效（标题文案不改）。

**标签页挂载语义**：antd Tabs 默认"首次激活后挂载并保留"。自管标签必须保持：`visited` 集合，`active===key || visited[key]` 才渲染，非 active 用 `hidden` 隐藏——**不得**四页同时挂载（会让未访问页立刻发 API），也**不得**切换即卸载（会丢扫描结果/勾选）。

**截图**：产物写 `webui/shots/`（不入库）；分辨率 1440×900 与 480×900；**禁止连接真机**，一切"已连接"状态来自 CDP 夹具。

## Review Focus

1. **SSE 夹具与轮询互相覆盖**——`/api/events` 若不夹具化，真实 state 事件会把已连接状态打回未连接，截图全错 → 属 Task 4：`fixtures.mjs` 每个 variant 的 SSE body 必须含同 variant 的 `state` 事件；`screenshot.mjs` 以 `.led--on`（已连接灯）出现为就绪判据，而不是只等 load 事件。
2. **标签页挂载语义回归**（多挂载→多余 API；即卸载→状态丢失）→ 属 Task 3：render-smoke 的 `App` 用例新增断言 `html.indexOf('Virtual Clients') === -1`（首屏不渲染无线页），并保留 WirelessTab 顺序断言（切换后内容仍在由 `visited` 逻辑保证，代码审查该步核对）。
3. **字体没进产物 / url() 404**（`public/` 绝对路径在非根挂载会断；本次改走 `src/assets` 让 Vite 相对化）→ 属 Task 1：Step 5 断言 `dist/assets/*.woff2` ≥5 个且 CSS 中无 `/fonts/` 绝对引用；Task 4/11 截图目检字形确为 Plex。
4. **暗色下浮层对比度不足**（Select 下拉、message 通知、Modal、空表文字）→ 属 Task 11：截图检查清单逐项列 Select 展开态与一次连接失败 message（夹具让 `/api/connect` 返回 error 即可触发），按 spec §10 调 `theme.ts`。
5. **改动没进构建 / 看到旧页面**（服务读 `webapp/static` 而非 `webui/dist`；浏览器缓存）→ 每个视觉任务末尾的 build + 同步 + `Compare-Object` 无输出；Task 11 终检 `index.html` 字节一致，截图用全新 `--user-data-dir`（无缓存）。

---

### Task 1: 字体包 + 主题令牌 + 全局样式地基

**Files:**
- Create: `webui/src/assets/fonts/ibm-plex-sans-{400,500,600}.woff2`、`ibm-plex-mono-{400,500}.woff2`、`OFL.txt`
- Create: `webui/src/theme.ts`
- Create: `webui/src/styles.css`（本任务只写基础层：@font-face、`:root` 变量、body、焦点环、reduced-motion、滚动条；布局类留给 Task 3/6）
- Modify: `webui/src/main.tsx`（加 `import './styles.css'`）
- Modify: `webui/src/App.tsx`（`<ConfigProvider theme={themeConfig} locale=...>`，其余不动）

**Interfaces:**
- Produces: `theme.ts` 导出 `export const COLOR`（上表 11 个色值，`as const`）与 `export const themeConfig: ThemeConfig`（`algorithm: theme.darkAlgorithm` + token：`colorPrimary: COLOR.amber`、`colorError: COLOR.bad`、`colorBgBase: COLOR.app`、`colorTextBase: COLOR.text`、`colorTextLightSolid: '#141B22'`（琥珀底上的深色文字）、`borderRadius: 4`、`fontSize: 13`、`controlHeight: 32`、`fontFamily` 用上面字体栈；`components`：`Table { headerBg: COLOR.raised, rowHoverBg: '#1E2833', borderColor: COLOR.line }`、`Input/Select { colorBgContainer: '#151D24' }`、`Button { primaryShadow: 'none' }`）。后续任务全部从 `theme.ts` 取色，**禁止**在组件里写死色值。

- [ ] **Step 1: 下载字体到 `webui/src/assets/fonts/`**

Run（仓库根，5 个 woff2 + LICENSE，URL 见 Global Constraints；逐个 `Invoke-WebRequest -OutFile`，任何一个非 200 即停下回报）。

Expected: 6 个文件落盘，woff2 各约 19KB（`Get-ChildItem webui\src\assets\fonts` 确认）。

- [ ] **Step 2: 写 `webui/src/theme.ts`**

按 Interfaces 的精确值写出 `COLOR` 与 `themeConfig`（`import { theme, type ThemeConfig } from 'antd'`）。

- [ ] **Step 3: 写 `webui/src/styles.css` 基础层**

- 5 个 `@font-face`（`src: url('./assets/fonts/ibm-plex-sans-400.woff2') format('woff2')`，相对路径；`font-display: swap`）；
- `:root` 变量：Global Constraints 色表同名 CSS 变量（`--bg-app` 等）；
- `body { background: var(--bg-app); color: var(--text); font-family: <Plex 栈>; font-size: 13px; line-height: 1.55; }`；
- `:focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; }`；
- `@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; } }`；
- WebKit/滚动条暗色样式（`::-webkit-scrollbar` 宽 8px、thumb `#2C3945`）。

- [ ] **Step 4: 接线 `main.tsx` 与 `App.tsx`**

`main.tsx` 首行 import；`App.tsx` 的 `ConfigProvider` 加 `theme={themeConfig}`（保留 `locale` 与 `card` prop 之外的东西不动——`card` prop 可删，Task 2 起不再用 Card）。

- [ ] **Step 5: 验证——类型检查、构建、字体进产物**

Run（cwd = `webui/`，按 Global Constraints 注入 PATH）：`typecheck` → `build`。
Expected: 两步 exit 0。再跑：
```powershell
(Get-ChildItem dist\assets\*.woff2).Count        # ≥ 5
Select-String -Path dist\assets\*.css -Pattern '/fonts/'   # 无输出（不允许绝对路径）
```

- [ ] **Step 6: render-smoke 基线不回归**

按 Global Constraints 打包运行 render-smoke。Expected: 7 用例全 OK、exit 0。

---

### Task 2: `Panel` 与 `StatusChip` 基础组件（TDD）

**Files:**
- Create: `webui/src/components/Panel.tsx`
- Create: `webui/src/components/StatusChip.tsx`
- Test: `webui/scripts/render-smoke.tsx`（加 2 个用例）
- Modify: `webui/src/styles.css`（`.panel*`、`.chip*` 两节）

**Interfaces:**
- Consumes: Task 1 的 `COLOR`（仅 styles.css 用 CSS 变量，组件不含色值）。
- Produces（后续所有面板化任务依赖）:
  - `export default function Panel(props: { title: React.ReactNode; meta?: React.ReactNode; children: React.ReactNode }): JSX.Element` —— 结构 `<section class="panel"><header class="panel__head"><h2 class="panel__title">…</h2><div class="panel__meta">…</div></header><div class="panel__body">…</div></section>`；`.panel` 底 `--bg-panel`、边框 1px `--line`、圆角 4；`.panel__head` 与 body 之间 1px 分隔线；标题 16px/600。
  - `export type ChipTone = 'ok' | 'warn' | 'bad' | 'live' | 'neutral';`
  - `export default function StatusChip(props: { tone: ChipTone; pulse?: boolean; children: React.ReactNode }): JSX.Element` —— `<span class="chip chip--{tone}"><i class="chip__dot" aria-hidden="true"></i>文字</span>`；`pulse` 时 dot 加 `.chip__dot--pulse`（仅 `live` 用）。**颜色永远配文字**，色值在 styles.css（`--ok/--warn/--bad`）。

- [ ] **Step 1: 写失败测试——render-smoke 加 2 用例**

在 `cases` 中加入（保持既有 7 个不动）：

```tsx
  Panel: wrap(<Panel title="Panel Title" meta="meta-right">body-text</Panel>),
  StatusChip: wrap(
    <>
      <StatusChip tone="ok">online</StatusChip>
      <StatusChip tone="warn">offline</StatusChip>
      <StatusChip tone="bad">disconnect</StatusChip>
      <StatusChip tone="live" pulse>capturing</StatusChip>
      <StatusChip tone="neutral">idle</StatusChip>
    </>
  ),
```

并在 `try` 块中加断言：`Panel` 用例要求 `html` 含 `panel__title` 与 `Panel Title`；`StatusChip` 用例要求依次含 `chip--ok`、`chip--warn`、`chip--bad`、`chip--live`、`chip--neutral`、`chip__dot--pulse`（任一缺失即 `throw`，错误信息点名缺哪个）。顶部 import 两个新组件。

- [ ] **Step 2: 打包运行，确认按预期失败**

Run（cwd = `webui/`）esbuild + node（Global Constraints）。Expected: esbuild 报 `Could not resolve "./components/Panel"`（同理 StatusChip），exit ≠ 0——失败原因正是缺组件，继续。

- [ ] **Step 3: 实现两个组件 + 对应样式**

按 Interfaces 签名实现；`styles.css` 增 `.panel` / `.chip` 两节（含 `.chip--ok{color:var(--ok)}` 等与 dot 底色、`--pulse` 的 `@keyframes` 呼吸 1.6s、`prefers-reduced-motion` 已在 Task 1 全局关停）。

- [ ] **Step 4: 再跑冒烟**

Expected: 9 用例全 OK、exit 0。

- [ ] **Step 5: 类型检查 + 构建**

`typecheck` + `build`，Expected: exit 0。（本任务不接线任何页面，Task 3 起才使用。）

---

### Task 3: App 三段骨架 + `SideRail` + 删除 `HeaderBar`（TDD）

**Files:**
- Create: `webui/src/components/SideRail.tsx`
- Delete: `webui/src/components/HeaderBar.tsx`
- Modify: `webui/src/App.tsx`（骨架、标签自管、`visited` 懒挂载）
- Modify: `webui/src/i18n/translations.ts`（+1 key `connect_hint`）
- Test: `webui/scripts/render-smoke.tsx`（HeaderBar 用例 → SideRail×2；App 用例加断言）
- Modify: `webui/src/styles.css`（`.app-shell/.rail/.main/.console` 布局节 + `.nav*`）

**Interfaces:**
- Consumes: `Panel` 不用；`themeConfig`（Task 1）、`COLOR`。
- Produces:
  - `export type TabKey = 'system' | 'wireless' | 'wired' | 'capture';`
  - `export default function SideRail(props: { active: TabKey; onNavigate: (key: TabKey) => void }): JSX.Element` —— 自上而下四段（1px 分隔线分区、**无文字小标题**，spec §6）：
    1. 头部：`.led`（连接指示灯，`connected ? 'led led--on' : 'led'`）+ 应用名（20px/600，`t('app_title')`）+ 状态词（`t('connected')`/`t('disconnected')`，`--ok`/`--dim`）；
    2. 连接段：**未连接**=地址/用户名/密码三个 label 上置的输入框 + 提示语 `t('connect_hint')` + 全宽「连接」主按钮；**已连接**=状态块（LED + `t('connected')` + `appState.host` 等宽）+「断开」按钮。表单状态与逻辑**原样迁移自 HeaderBar**（`host` localStorage/server `last_host` 记忆、`connecting/disconnecting/exiting`、message 文案、`modal.confirm` 退出、`handleLanguage`）；
    3. 导航段：四个 `<button role="tab">`，图标依次 `DesktopOutlined / WifiOutlined / ApiOutlined / CameraOutlined`，标签 `t('tab_system') / t('tab_scan_create') / t('tab_wired') / t('tab_capture')`，激活态左 3px 琥珀条（`.nav__item--active`）；容器 `role="tablist"`、`aria-orientation="vertical"`，**方向键上下移动焦点并激活**（ArrowUp/ArrowDown/Home/End，`e.preventDefault()`），`aria-selected` 同步；
    4. 底部段：语言 `Select`（en/中文，`handleLanguage` 原样迁移）+「退出」危险按钮（`PoweroffOutlined`，confirm 逻辑原样迁移）。
  - `App.tsx`：`const [active, setActive] = useState<TabKey>('system')`、`const [visited, setVisited] = useState<Set<TabKey>>(new Set(['system']))`；渲染 `active===k || visited.has(k)`，非 active 加 `hidden` 属性且 `role="tabpanel"` `aria-labelledby` 对应 tab id；外壳结构：
    ```
    .app-shell (flex, height:100vh, overflow:hidden)
      <SideRail …/>            // .rail 264px, overflow-y:auto
      .main (flex:1, column, min-width:0)
        .main__body (flex:1, overflow-y:auto, padding 24px)  → 四个 pane
        <LogPanel …/>          // .console，本任务只挪位置，Task 6 再重做样式
    ```
    `ConfigProvider`、SSE 订阅、`contextValue` 全部保留。
  - 侧栏 ≤980px：`.app-shell` 改 `flex-direction: column; height: auto; overflow: visible`，`.rail` 变横排块（连接段与仪表横排、`.nav` 横向可滚动、语言/退出靠右），`.main__body` 内边距收到 12px（只写 CSS，不改组件结构）。

- [ ] **Step 1: 写失败测试——render-smoke 改造**

- 把 `HeaderBar` 用例换成两个：
  ```tsx
  SideRailDisconnected: wrap(<SideRail active="system" onNavigate={() => undefined} />),
  SideRailConnected: wrapConn(<SideRail active="wired" onNavigate={() => undefined} />),
  ```
  新增 `wrapConn`：与 `wrap` 相同，但 `AppContext.Provider` 的 value 为
  `{ appState: { connected: true, host: '192.168.1.1', …AppState 最小字段 }, setAppState: …, refreshState: …, connected: true }`（`AppState` 用 `api.ts` 字段补齐：`radios: []`、`max_stas: 19`、`vif_indices: {}`、`locks: {vif:false,wired:false,lan_ip:false}`、`poll: {vif_interval:10,wired_interval:10}`、`captures: []`、`language: 'en'`、`username: 'root'`、`last_host: ''`）。
- 断言：Disconnected 含 `BPi Address:` 且含 `>Connect<`；Connected 含 `Disconnect` 且 **不含** `BPi Address:`，且含 `192.168.1.1`；两者的 nav 都含四个标签 `System`、`Virtual Wireless Clients`、`Virtual Wired Clients`、`Capture`。
- `App` 用例追加：`if (html.indexOf('Virtual Clients') !== -1) throw new Error('first render must not mount the wireless pane')`。
- import 改为 `SideRail`（`HeaderBar` 的 import 删除）。

- [ ] **Step 2: 打包运行，确认按预期失败**

Expected: esbuild `Could not resolve "./components/SideRail"`，exit ≠ 0。

- [ ] **Step 3: 实现 `SideRail.tsx`**

按 Interfaces 逐段实现；连接/断开/退出/语言逻辑从 `HeaderBar.tsx` **原样搬移**（含 `useEffect` 的 host 记忆、`localStorage` 容错），只把 JSX 结构换成侧栏分段、按钮换主/次样式、加 `.led`。搬移完成后删除 `HeaderBar.tsx`。i18n 加 `connect_hint`（en/zh 成对，值见 Global Constraints）。

- [ ] **Step 4: 重写 `App.tsx` 骨架 + 标签自管**

按 Interfaces 的结构与 `visited` 规则改；`Tabs` 从 antd 与本文件中移除；`LogPanel` 移入 `.main__body` 之后的 footer 位（其内部样式本任务不动）。四个 pane 组件的 import 不变。
- [ ] **Step 5: 写 `.app-shell/.rail/.main/.console/.nav` 布局样式**

含 ≤980px 响应式（Interfaces 末条）；`.main__body` 内容左对齐、`max-width: 1440px`（spec §5.3，仪器式左锚定，不居中）。注意选择器单一类、避免与 antd 类打架（`.console .ant-btn` 这类嵌套只在必要时写）。

- [ ] **Step 6: 冒烟——按预期通过**

打包运行 render-smoke。Expected: 10 用例全 OK、`All render smoke tests passed.`、exit 0（含新的 App 不挂载无线页断言）。

- [ ] **Step 7: 类型检查 + 构建 + 同步静态**

`typecheck` → `build` → 同步 + `Compare-Object` 无输出（Global Constraints）。

- [ ] **Step 8: 目检骨架（截一张）**

```powershell
New-Item -ItemType Directory -Force webui\shots | Out-Null
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless=new --disable-gpu --user-data-dir="$env:TEMP\bpi-shot-profile" --window-size=1440,900 --screenshot="webui\shots\00-skeleton.png" http://127.0.0.1:8765
```
Expected: 文件生成；用 `read` 工具看图确认——左侧竖栏、四段分区、琥珀焦点/激活条、暗色底已生效（此张不校验数据，服务端状态随意）。

---

### Task 4: CDP 截图工具 + 夹具（不碰真机）

**Files:**
- Create: `webui/scripts/fixtures.mjs`
- Create: `webui/scripts/screenshot.mjs`
- Output: `webui/shots/*.png`

**Interfaces:**
- Produces（后续所有视觉任务与 Task 11 依赖）:
  - `fixtures.mjs`：`export function fixtures(variant)`，`variant ∈ 'disconnected' | 'empty' | 'data' | 'capturing'`，返回 `{ routes: Array<{ method, match, body, contentType? }>, events: string }`。路由表（body 一律包 `{ ok: true, data }` 信封，字段按 `webui/src/api.ts` 类型）：
    | 请求 | data |
    |---|---|
    | `GET /api/state` | `AppState`（`connected: variant!=='disconnected'`；`host:'192.168.1.1'`、`radios` 2 条（radio0 2.4G ch6 / radio1 5G ch36）、`max_stas:19`、`vif_indices` 按 variant、`locks` 全 false、`poll` 10/10、`captures` 按 variant、`language:'en'`、`default_save_dir:'C:\\\\Captures'`） |
    | `GET /api/system/info` | `SystemInfoData`：`board.model='BPI-R3 Mini'`、`kernel='6.6.30'`、`release {distribution:'OpenWrt', version:'24.10'}`、`uptime=273600`、`load=[3400,2900,2100]`、`memory {total: 512*1024*1024, available: 302*1024*1024}`、`root {total: 1024000, free: 612000}`、`temperatures {cpu:47, wifi_2g:44, wifi_5g:45}`、`fan {visible:true, mode:'auto', enable:1, pwm:128}`、`lan_ip:'192.168.1.1'` |
    | `GET /api/vifs/status` | `[]`（empty/disconnected）或 6 行（`data`：3 online / 2 offline / 1 disconnect，`band` 混 2g/5g，`ip_address` 形如 `192.168.1.1xx`，`macaddr` `02:…`） |
    | `GET /api/wired/status` | `[]` 或 4 行（`vlan_id` 有 10/20/null/null，三态混合） |
    | `GET /api/capture/status` | `[]`（其余）或 2 行 `capturing`（`capturing` variant：`mon0` ch26 / `mon1` ch149，`packets`/`size_bytes` 有值） |
    | `GET /api/simulation/status` | `{running:false, rows:[]}` 或 `{running:true, rows:4 行}`（running/success/failed/queued 各 1，`bytes`/`speed_bps` 有值） |
    | `POST /api/scan?*` | `{ job_id:'scan-1' }` |
    | `GET /api/jobs/scan-1` | `{ id:'scan-1', kind:'scan', state:'done', result: 8 条 ApInfo }`（SSID/BSSID/信道 1–13 与 36–61、signal −38…−82、`uci_encryption` 混 `psk2/sae/none`） |
    | `GET /api/events` | `contentType: 'text/event-stream'`，body = 依次 `state`、`vifs`、`wired`、`capture-stats`（按 variant）、`sim-progress`、6 条 `log`（INFO×4/WARN×1/ERROR×1，含 `text` 中英文皆可的英文句子）各一帧：`data: <json>\n\n` |
    | 其余 `/api/*` | **不匹配则 `continueRequest` 放行**（真机无关，服务端本来也没连） |
  - `screenshot.mjs`：`node scripts/screenshot.mjs` 一次跑完固定矩阵，写 `webui/shots/`：
    | 文件 | variant | tab | 尺寸 | 备注 |
    |---|---|---|---|---|
    | `01-disconnected-system.png` | disconnected | system | 1440×900 | 侧栏表单态 |
    | `02-empty-wireless.png` | empty | wireless | 1440×900 | 空状态文案 |
    | `03-data-wireless.png` | data | wireless | 1440×900 | AP 表 + 客户端表 |
    | `04-data-wired.png` | data | wired | 1440×900 | 有线表 + 仿真面板 |
    | `05-capturing-capture.png` | capturing | capture | 1440×900 | REC 红点 |
    | `06-data-wireless-narrow.png` | data | wireless | 480×900 | 响应式 |
    | `07-data-wired-zh.png` | data | wired | 1440×900 | `localStorage['bpi-vif-manager-lang']='zh'` 后刷新 |

  CDP 流程（零依赖，算法由本步定死）：spawn `msedge --headless=new --remote-debugging-port=9333 --user-data-dir=<临时目录> --no-first-run about:blank` → `fetch('http://127.0.0.1:9333/json/new?http://127.0.0.1:8765', {method:'PUT'})` 取 `webSocketDebuggerUrl` → 内置 `WebSocket` 连上 → `Page.enable` + `Fetch.enable {patterns:[{urlPattern:'*127.0.0.1:8765/api*', requestStage:'Request'}]}` → `Fetch.requestPaused` 时按 `method+url` 查 `fixtures(variant).routes`：命中则 `Fetch.fulfillRequest { responseCode:200, responseHeaders:[{name:'Content-Type',value:contentType??'application/json'}], body: base64(body) }`，未命中 `Fetch.continueRequest` → `Page.navigate` → 轮询 `Runtime.evaluate` 直到 `.led--on` 存在（disconnected 轮询到 `.rail` 存在即可）→ 按 tab 点击 `[role=tab]`（`document.querySelectorAll('[role=tab]')[i].click()`，等 300ms）→ `Page.captureScreenshot {format:'png'}` → `fs.writeFileSync`。收尾 kill Edge。任何一步 CDP 报错即 `console.error` + `process.exit(1)`。

- [ ] **Step 1: 写 `fixtures.mjs`**

按路由表逐条实现（`data` 与 `capturing` 共享底座、按 variant 覆盖字段；SSE body 用数组 `join('')` 拼帧）。

- [ ] **Step 2: 写 `screenshot.mjs`**

按流程骨架实现；`shots/` 目录不存在则 `mkdirSync`。

- [ ] **Step 3: 探活服务，跑工具**

Run: `Invoke-WebRequest http://127.0.0.1:8765/api/state`（401/200 都算活；连不上则按 Global Constraints 起 launcher 并记下 URL）。
Run（cwd = `webui/`）：`& $nodeDir\node.exe scripts\screenshot.mjs`（先构建同步过：本任务前应已跑过 Task 3 Step 7）。
Expected: exit 0，`webui/shots/` 7 张全部生成、每张 >50KB。

- [ ] **Step 4: 自检截图（夹具是否生效）**

用 `read` 工具看 `01`（应为**未连接**表单态）与 `03`（应为**已连接**、AP 表 8 行、客户端表 6 行）。
Expected: 两态与夹具一致——若 03 显示未连接，即 Review Focus 1（SSE 覆盖），回改 `fixtures.mjs` 的 `state` 帧后重跑 Step 3。

---

### Task 5: `system-info` 提升到 context + 侧栏仪表（TDD）

**Files:**
- Modify: `webui/src/app-context.ts`（+2 字段）
- Modify: `webui/src/App.tsx`（唯一轮询点）
- Modify: `webui/src/components/SystemTab.tsx`（删本地轮询，改用 context）
- Modify: `webui/src/components/SideRail.tsx`（+仪表段）
- Test: `webui/scripts/render-smoke.tsx`（context 值 + 断言）
- Modify: `webui/src/styles.css`（`.vitals`、`.meter*`、`.led--on` 光晕、连接瞬间动画）

**Interfaces:**
- Produces:
  - `AppContextValue` 增加：`sys: SystemInfoData | null` 与 `refreshSystem: () => Promise<void>`（默认值 `null` / `async () => undefined`）。
  - App：`refreshSystem = useCallback(async () => { try { setSys(await apiGetSystemInfo()); } catch { /* 不可达时保留上一帧 */ } }, [])`；`connected` 时首拉 + `setInterval(…, 5000)`（唯一实例），断开即清。
  - SideRail 第 2 段之后插入仪表段（仍无文字小标题）：
    - CPU：`SegmentBar(label: string, pct: number)` → `<div class="meter" role="meter" aria-valuenow/-valuemin/valuemax aria-label={label}>` 10 个 `<i class="meter__seg{ --on}">`，`filled = Math.round(pct/10)`；右侧等宽数字 `pct.toFixed(0)%`；
    - 内存：同上，值 = `((1-avail/total)*100)`；
    - 温度：28px 等宽 `47°C`（`cpuTemp>80` 加 `.readout--hot`（`--bad`）与 ⚠ 字符）；
    - 风扇**不进侧栏**（控制留在 SystemTab）。
  - 连接瞬间编排（spec §8，唯一非交互动效）：`connected` 由 false→true 时给 `.rail` 加 `.rail--lit` 600ms——`.led--on` 亮起 240ms、`.meter__seg--on` 按 `--i` 延迟 30ms 逐段点亮 400ms ease-out；`prefers-reduced-motion` 下 Task 1 全局规则已关停。
  - SystemTab：删 `sys/loading/fetchInfo/interval`，改 `const { sys, refreshSystem } = useAppContext()`；刷新按钮包一层本地 `refreshing` state 调 `refreshSystem()`；风扇成功、LAN 成功后调 `refreshSystem()`（LAN 那处原本还有 `refreshState()`，保留）。

- [ ] **Step 1: 写失败测试——render-smoke**

- `wrap`/`wrapConn` 的 context value 补 `sys`（用 `fixtures` 同款 `SystemInfoData`：cpu 47、load `[3400,2900,2100]`、memory 512MB/302MB）与 `refreshSystem: async () => undefined`；
- `SideRailDisconnected` 断言追加：`html` 含 `47°C`、`CPU Load`、`41%`（(1−302/512)≈41）三者任一缺失即 throw 点名。

- [ ] **Step 2: 打包运行，确认按预期失败**

Expected: 断言失败 `SideRailDisconnected: Error: missing …`（SideRail 尚无仪表段），其余用例 OK，exit 1。

- [ ] **Step 3: 实现——context 字段 + App 轮询**

`app-context.ts` 按 Interfaces 加字段与默认值；`App.tsx` 加 `sys` state、`refreshSystem`、唯一 5s 轮询 effect，并把两者放进 `contextValue`。

- [ ] **Step 4: 实现——SystemTab 改造**

按 Interfaces：删本地 fetch/interval，`fetchInfo` 引用全部替换为 `refreshSystem`；`loading` 换成本地 `refreshing`；确认 `sys?.fan.visible`、`sys?.lan_ip` 等读取路径不变（仍是 `sys`）。

- [ ] **Step 5: 实现——SideRail 仪表段 + 样式**

按 Interfaces；`styles.css` 加 `.vitals/.meter/.readout` 与 `.rail--lit` 动画节。

- [ ] **Step 6: 冒烟通过**

Expected: 10 用例全 OK、exit 0。

- [ ] **Step 7: 类型检查 + 构建 + 同步 + 截图**

`typecheck` → `build` → 同步 + `Compare-Object` 无输出 → `node scripts/screenshot.mjs`（cwd `webui/`）→ `read` 看 `03-data-wireless.png`：侧栏应出现 CPU/内存分段条与 `47°C`。
Expected: 全部通过；仪表读数与夹具一致。

---

### Task 6: 日志控制台纸带

**Files:**
- Modify: `webui/src/components/LogPanel.tsx`
- Modify: `webui/src/styles.css`（`.console*` 一节）
- （无 i18n 改动、无逻辑改动：保留 `logs` prop、1000 条截断、自动滚动、折叠默认展开）

**Interfaces:**
- Produces: 结构 `<footer class="console">` + `<button class="console__toggle" aria-expanded={open} aria-controls="log-body">`（`t('logs_title')` + `({logs.length})` + Up/Down 图标，**必须是 button**——spec §9.6 要求 Enter/Space 可用）+ 展开体 `<div id="log-body" class="console__body">`。
- 样式：`.console` 底 `--bg-panel`、上 1px `--line`；body 高 180px、`overflow-y:auto`、等宽 12px/行高 1.5、背景 `#10161C`；每行 `.log-line` 三列——时间戳（`--dim`、`font-variant-numeric: tabular-nums`、固定宽）、级别（`log-line--info/warn/error` 用 `--text/amber/bad` 色**字**，不用 antd Tag）、正文（`pre-wrap` 断词）；折叠后只剩 34px 标题条。

- [ ] **Step 1: 改造 `LogPanel.tsx`**

按 Interfaces：Tag 换自绘级别字色，头行改 `button`（保留原 `onClick` 切换、`aria-label`），其余逻辑（`bodyRef` 自动滚底、`open` 默认 true）不动。

- [ ] **Step 2: 写 `.console*` 样式**

- [ ] **Step 3: 冒烟 + 类型检查 + 构建 + 同步**

Expected: render-smoke 的 `LogPanel` 用例 OK（10 用例全绿）、`typecheck`/`build` exit 0、`Compare-Object` 无输出。

- [ ] **Step 4: 截图核对**

`node scripts/screenshot.mjs` → `read` 看 `03-data-wireless.png` 底部：应有 6 条夹具日志，时间戳对齐、WARN/ERROR 为琥珀/红字。

---

### Task 7: SystemTab 面板化

**Files:**
- Modify: `webui/src/components/SystemTab.tsx`（6 张 `Card` → `Panel`，仅展示层）
- Modify: `webui/src/styles.css`（`.panel` 内 `Descriptions` 密度与数值等宽类）

**Interfaces:**
- Consumes: `Panel`（Task 2）、context `sys/refreshSystem`（Task 5）。
- 不改：全部 handler、`Upload.Dragger`、`Progress`、`Alert`、刷新按钮位置（面板右上 `meta` 槽）。

- [ ] **Step 1: 替换为 `Panel`**

六个卡片（设备信息/系统状态/温度/风扇控制/LAN 网络/软件包安装）逐个 `<Card size="small" title={…}>` → `<Panel title={…}>`，标题文案 key 原样；刷新按钮挪进第一个 `Panel` 的 `meta`。数值类字段（内核、CPU 负载、内存、存储、温度、LAN IP）加 `class="mono"`（`styles.css` 里 `.mono{font-family:var(--font-mono); font-variant-numeric: tabular-nums}`）；`Descriptions` 的 label 走 `--dim`、行距收紧（`.panel .ant-descriptions-item-label{color:var(--dim)}` 等**单类选择器**，避免与 antd 打架）。

- [ ] **Step 2: 冒烟 + 类型检查 + 构建 + 同步**

Expected: 10 用例 OK（SystemTab 用例仍渲染设备信息标题）、exit 0、`Compare-Object` 无输出。

- [ ] **Step 3: 截图核对**

`screenshot.mjs` → `read` 看 `01-disconnected-system.png`（未连接时面板应有 `—` 占位、无崩版）与 `03`（若要单独核对 system 有数据态，临时把 `01` 的 variant 换 `data` 跑一次并保留为 `08-system-data.png`——夹具已有 system/info 数据，`AppState.connected=true` 即会拉取）。

---

### Task 8: 无线页（ScanPanel + ClientTable）面板化 + StatusChip + 空状态

**Files:**
- Modify: `webui/src/components/ScanPanel.tsx`（2 Card → Panel；AP 表数据列 mono）
- Modify: `webui/src/components/ClientTable.tsx`（Card → Panel；Tag → StatusChip；MAC/IP 列 mono；工具行位置不变）
- Modify: `webui/src/i18n/translations.ts`（+2 key：`empty_scan`、`empty_clients`，值见 Global Constraints）
- Modify: `webui/src/styles.css`（表格 mono 列、空状态样式）

**Interfaces:**
- Consumes: `Panel`、`StatusChip`（tone 映射：`online→ok`、`offline→warn`、`disconnect→bad`）。
- Produces: 两表 `locale.emptyText` 分别为 `t('empty_scan')` / `t('empty_clients')`（antd Table `locale` prop 已有先例：WiredTab 的 `wired_no_clients`）。
- 不改：`ENCRYPTION_OPTIONS`、单选/勾选逻辑、`scroll.y` 300/360、排序器、`rowSelection`、全部 handler、`bandLabel`、CSV 导出。
- mono 列（`onCell`/`onHeaderCell` 返回 `className:'mono'`）：AP 表 `bssid/ch/signal`，客户端表 `macaddr/ip_address`。

- [ ] **Step 1: i18n 加 2 个 key（中英成对）**

- [ ] **Step 2: 改造两个组件**

按 Interfaces（Card→Panel、Tag→StatusChip、mono `onCell`、`emptyText`）。`STATE_COLOR` 常量删除（色已由 tone承担）。

- [ ] **Step 3: 冒烟——重点保住顺序断言**

打包运行。Expected: 10 用例全 OK，**WirelessTab 顺序断言（Scan → Associate → Virtual Clients）必须仍绿**——若 FAIL，说明面板化改动碰了标题文案，回退文案改动。

- [ ] **Step 4: 类型检查 + 构建 + 同步**

Expected: exit 0、`Compare-Object` 无输出。

- [ ] **Step 5: 截图核对**

`screenshot.mjs` → `read` 看 `02-empty-wireless.png`（空状态两行新文案居中、无 `No data`）与 `03-data-wireless.png`（状态芯片带色点文字、MAC/BSSID/信号等宽对齐）。

---

### Task 9: 有线页 + 仿真面板面板化

**Files:**
- Modify: `webui/src/components/WiredTab.tsx`（Card → Panel；Tag → StatusChip；MAC/VLAN/IP mono）
- Modify: `webui/src/components/SimPanel.tsx`（Card → Panel；Tag → StatusChip；流量/速度 mono；`Select width 460`、`Input width 420` 改 `style={{ maxWidth: … }}` 以免窄屏溢出）
- Modify: `webui/src/styles.css`（如需补充）

**Interfaces:**
- Consumes: `Panel`、`StatusChip`（VIF/有线三态同 Task 8 映射；仿真 tone：`queued→neutral`、`running→live(pulse)`、`success→ok`、`failed→bad`、`stopped→warn`）。
- 不改：VLAN 校验（1–4094）、创建/删除/刷新/导出/轮询间隔 handler、`SimRow` 删除按钮的 disabled 规则、`downloadPresets`。

- [ ] **Step 1: 改造 `WiredTab.tsx` 与 `SimPanel.tsx`**

按 Interfaces；两处 `<Card size="small" title>` 与 `style={{marginTop:12}}` 的间距改由 `WirelessTab/WiredTab` 现有 grid/gap 承担（WiredTab 目前是 `<>` 包两块，改为带 `gap` 的纵向容器，视觉与 spec §6 一致）。

- [ ] **Step 2: 冒烟 + 类型检查 + 构建 + 同步**

Expected: 10 用例 OK、exit 0、`Compare-Object` 无输出。

- [ ] **Step 3: 截图核对**

`read` 看 `04-data-wired.png`：有线表 4 行三态芯片、仿真表 4 行（含 running 红点呼吸）、预置链接下拉不再顶破布局。

---

### Task 10: 抓包页面板化 + REC 状态

**Files:**
- Modify: `webui/src/components/CaptureTab.tsx`（2 Card → Panel；Tag → StatusChip；iface/channel/packets/size mono）
- Modify: `webui/src/styles.css`（如需）

**Interfaces:**
- Consumes: `Panel`、`StatusChip`（`capturing→live + pulse`、`stopped/idle→neutral`）。
- 不改：双频 checkbox/信道/带宽选项、`CHANNELS_2G/5G`、`BANDWIDTHS`、保存路径、启停 handler、**双击行停止**（`onRow.onDoubleClick`）、SSE `capture-stats` 合并逻辑、radio 预选信道 effect。

- [ ] **Step 1: 改造 `CaptureTab.tsx`**

按 Interfaces。

- [ ] **Step 2: 冒烟 + 类型检查 + 构建 + 同步**

Expected: 10 用例 OK、exit 0、`Compare-Object` 无输出。

- [ ] **Step 3: 截图核对**

`read` 看 `05-capturing-capture.png`：两行 `capturing` 为带呼吸红点的芯片，包数/大小等宽，「双击表格行可停止」提示仍在。

---

### Task 11: 五态验收 + 回归 + 交付

**Files:**
- 产出: `webui/shots/01…08` 全矩阵（Task 4 矩阵 + Task 7 的 `08-system-data.png`）
- 可能微调: `webui/src/theme.ts`（按目检调对比度，spec §10）

- [ ] **Step 1: 全量构建与同步终检**

`typecheck` → `build` → 同步 → `Compare-Object`（index.html 字节一致）→ render-smoke 10 用例 exit 0。

- [ ] **Step 2: 跑 Python 回归**

Run（仓库根）：`.build-venv\Scripts\python.exe -m pytest tests/ -v`（系统 Python 3.12 亦可；`runtime\python` 没有 pytest）。
Expected: 281 passed（基线由评审实测）。失败即停——本应零 Python 改动，失败意味着误碰了 `src/`。

- [ ] **Step 3: 全矩阵截图 + 对照检查清单逐张目检**

跑 `node scripts/screenshot.mjs`，用 `read` 逐张核对：
1. **对比度**：正文/次级文字/芯片文字在各自底色上清晰（正文 ≥4.5:1；`--bad`/`--warn` 不达标就调 `theme.ts` 与 CSS 变量后重跑本任务 Step 1–3）；
2. **五态齐全**：未连接 / 空表 / 有数据 / 抓包中 / 窄屏 480 / 中文，每张与夹具一致；
3. **浮层**（Review Focus 4）：`03` 中点一次「扫描」看 Select 展开态与下拉底色；连接失败 message 用 `01` 的表单填错地址手点一次（或临时把 `/api/connect` 夹具成 `{ok:false,error:{message:'auth failed'}}`）截图留存为 `09-message-error.png`；
4. **层级与留白**：面板标题—细线—内容的节奏一致，无双滚动条、无横向溢出（480px 张重点看）；
5. **字形**：标题/正文为 Plex Sans，MAC/IP/日志为 Plex Mono（回退系统字体即为字体任务失败）；
6. **动效**：reduced-motion 下无呼吸/扫值（可用 `--force-prefers-reduced-motion` 或系统设置验证，可选）。

- [ ] **Step 4: 键盘走查（人工/CDP `Runtime.evaluate` 均可）**

Tab 序：侧栏表单 → 连接 → 导航（方向键切换、Home/End）→ 主区控件 → 日志把手（Enter/Space 折叠）→ 语言/退出；全程 `:focus-visible` 琥珀焦点环可见。

- [ ] **Step 5: diff 自查**

`git status --short` 确认改动只落在：`docs/superpowers/{specs,plans}/2026-12-07-*`、`webui/src/**`、`webui/scripts/**`、`webui/index.html`（若动）、`src/bpi_vif_manager/webapp/static/**`（构建产物）；**无任何 git 提交**、`webui/` 与 `webapp/` 本就未入库。

- [ ] **Step 6: 交付**

把 `webui/shots/` 关键截图（至少 01/03/05/06 四张）与设计文档、本计划一并呈现给使用者目检；任何一条不过 → 回对应 Task 修正并重跑其验证步。
