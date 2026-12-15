# 白天主题（Light Theme）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为已交付的"设备前面板"暗色 UI 增加一等公民的白天主题：跟随系统 + 手动覆盖，双层（antd 算法 + CSS 变量）同步切换，浅底全令牌化并通过 AA 对比度与截图验收。

**Architecture:** 主题状态只有一个来源（`App` 的 `themeMode`：localStorage 显式值 > `prefers-color-scheme`，无显式值时实时跟随系统），同一状态同时驱动 `ConfigProvider theme={buildTheme(mode)}`（antd `darkAlgorithm ↔ defaultAlgorithm`）与 `<html data-theme>`（styles.css 变量覆盖层）——两层必须同切。`index.html` 内联脚本在 React 挂载前写好 `data-theme` 防首屏闪屏。截图矩阵新增 4 个主题态（含两个分支探针），像素审计改为按主题双期望。

**Tech Stack:** React 18 + TypeScript + antd ^5.22.2 + Vite 5；零新依赖（`@ant-design/icons` 已有 Sun/Moon 类图标，缺则用 Bulb）。

**Spec:** `docs/superpowers/specs/2026-12-08-light-theme-design.md`（计划从 spec 出发，执行者两份都要读；该 spec 已撤销 2026-12-07 spec §2 的"暗色唯一主题"非目标）

## Global Constraints

**白天令牌（spec §5 精确值，`:root` 保持暗色为默认、`[data-theme='light']` 覆盖）**
- `--bg-app #E7ECF0` / `--bg-panel #F6F8FA` / `--bg-raised #FFFFFF` / `--bg-console #FFFFFF`
- `--text #1C2733` / `--text-dim #5C6A78` / `--line #D3DAE1`
- `--amber #F5A524` **两主题同值**（填充场景：按钮/LED/仪表段/激活条）
- 新增跨主题变量：`--bg-console`（暗 `#10161C`）、`--hover`（暗 `rgba(255,255,255,.04)` / 明 `rgba(28,39,51,.05)`）、`--focus`（暗 `#F5A524` / 明 `#8A5A00` 即 `--accent-ink`）、`--track`（暗 `#3A4855` / 明 `#D8DEE4`）
- 状态墨级（浅底）：`--ok #1E7F58` / `--warn #A05E00` / `--bad #C33D3D`（暗色保持 `#4FC08D/#E9A13B/#E46A6A`）
- antd 白天：`defaultAlgorithm` + `colorBgBase #F6F8FA`、`colorTextBase #1C2733`、`colorPrimary #F5A524`、`colorError #C33D3D`、`colorTextLightSolid #141B22`、`borderRadius 4`、`fontSize 13`、`controlHeight 32`；组件级 Input/Select 底 `#FFFFFF`、Table 表头 `#EDF1F4`、行悬停 `#EFF3F6`（其余沿用暗色版同名结构）

**行为**
- localStorage 键：`bpi-vif-manager-theme` ∈ `{'light','dark'}`；缺省跟随 `prefers-color-scheme`，`matchMedia` 变化仅在无显式值时跟随；手动点击即写入显式值（脱离跟随）
- `<html data-theme>` 由 App effect 写入；`index.html` 内联脚本（head、模块脚本之前）先行写入同一值
- 切换器：侧栏底部行、**语言 Select 之后、Exit 之前**（保住键盘探针前 6 站）；图标 `SunOutlined`/`MoonOutlined`（不存在则 `BulbOutlined` 回退，先验证）；`aria-label` = `t(mode==='light' ? 'theme_dark' : 'theme_light')`
- i18n **只新增 2 个 key**，中英成对：`theme_light: {en:'Switch to light theme', zh:'切换到白天主题'}`、`theme_dark: {en:'Switch to dark theme', zh:'切换到深色主题'}`

**工具链（cwd 见各步，全部实测过）**
```powershell
$nodeDir = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin"
$env:PATH = "$nodeDir;" + $env:PATH
# cwd=webui：
& "$nodeDir\node.exe" "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs" build   # 或 typecheck
$esbuild = "node_modules\.pnpm\@esbuild+win32-x64@0.21.5\node_modules\@esbuild\win32-x64\esbuild.exe"
& $esbuild scripts/render-smoke.tsx --bundle --platform=node --format=cjs --jsx=automatic --outfile=scripts/render-smoke.cjs
& "$nodeDir\node.exe" scripts/render-smoke.cjs
& "$nodeDir\node.exe" scripts\screenshot.mjs [filter]
# cwd=仓库根：Copy-Item -Recurse -Force webui\dist\* src\bpi_vif_manager\webapp\static\ ; Compare-Object 两 index.html 必须无输出
# 回归：python -m pytest tests/ -q（基线 283 passed）
```

**不变量**：不引新依赖、完全离线、不做任何 git 提交、不动 Python 业务逻辑（本次纯前端 + 静态产物）、既有文案与 13 个 render-smoke 用例语义不变、键盘探针前 6 站（rail-host → rail-user → rail-pass → Connect → System → Language）不变。

## Review Focus

1. **黑白混搭**（antd 算法与 `data-theme` 两层不同切：表格仍暗、面板已亮）→ T2 的 shots 12–15 断言 `document.documentElement.dataset.theme`，T3 像素审计对浅色 shot 要求浅底 + 深色文字像素（antd 表格若仍暗则浅底占比不达标直接失败）。
2. **跟随/覆盖三分支逻辑错**（手动选择后仍跟系统、或显式值读不出）→ T2 三探针：shot12 存 `light`→light；shot14 **无存储**+CDN 模拟 `prefers-color-scheme: light`→light；shot15 存 `dark`+模拟 OS light→**dark**。三分支各一断言。
3. **首屏闪屏**（React 挂载前旧主题闪现）→ T2 实现内联脚本；T3 用 `grep` 断言 `dist/index.html` 含 `data-theme` 内联脚本，且任一主题 shot 加载后 `data-theme` 即为期望值。
4. **浅底对比度/焦点环不达标**（状态墨级色、`--focus`）→ T3 程序化 WCAG 计算：`text/dim/ok/warn/bad on #F6F8FA` 与 `accent-ink on #E7ECF0` 全部 ≥4.5（焦点环 ≥3），不达标即调值重跑。
5. **键盘契约回归**（切换器插入改变 Tab 序、焦点环变量丢失）→ T2 约束切换器位置（language 之后）；T4 全矩阵跑既有键盘探针必须仍绿；`grep styles.css` 确认 `:focus-visible` 用 `var(--focus)`。

---

### Task 1: RED——截图工具主题支持 + 4 个主题探针 shot + 切换器冒烟断言

**Files:**
- Modify: `webui/scripts/screenshot.mjs`（per-shot 主题注入 + 新 shot 定义）
- Modify: `webui/scripts/render-smoke.tsx`（`baseContext` 补 `themeMode/setThemeMode`；`SideRailDisconnected` 加切换器断言）
- Output: `webui/shots/12…15*.png`

**Interfaces:**
- Consumes: 无（本任务只加测试/夹具，实现属 Task 2）。
- Produces: `screenshot.mjs` shot 新字段 `theme: 'light' | 'dark' | 'os-light' | 'os-dark'`——`light/dark` 经 `Page.addScriptToEvaluateOnNewDocument` 写 localStorage（与语言钉选同一机制，per-target 随会话销毁）；`os-*` **不写** localStorage，改用 `Emulation.setEmulatedMedia { features: [{ name: 'prefers-color-scheme', value: 'light'|'dark' }] }`。每张 shot 断言 `document.documentElement.dataset.theme` 等于期望值（light 系→`'light'`，dark/os-dark→`'dark'`）。渲染冒烟新断言：`SideRailDisconnected` 含 `Switch to light theme`（SSR 默认解析为 dark → 切换目标为 light）。

- [ ] **Step 1: render-smoke——baseContext 补字段 + 切换器断言（RED）**

`baseContext` 增加 `themeMode: 'dark' as const, setThemeMode: () => undefined`（wrap/wrapConn/wrapDegraded/wrapHot 共用，一处改）；`SideRailDisconnected` 断言块追加 `if (!html.includes('Switch to light theme')) throw new Error('rail must offer the theme toggle')`。

- [ ] **Step 2: screenshot.mjs——主题注入机制 + 4 张新 shot（RED）**

按 Interfaces 实现主题注入；SHOTS 追加：

| 文件 | theme | variant | tab | 尺寸 | 断言 |
|---|---|---|---|---|---|
| `12-light-data-wireless` | `light` | data | wireless | 1440×900 | `data-theme==='light'` |
| `13-light-disconnected` | `light` | disconnected | system | 1440×900 | `data-theme==='light'` |
| `14-os-light-follow` | `os-light` | data | system | 1440×900 | `data-theme==='light'`（无存储→跟随分支） |
| `15-os-light-override-dark` | `os-light`+存储 dark | data | wireless | 1440×900 | `data-theme==='dark'`（手动覆盖分支） |

shot15 需同时注入 theme=dark 的 localStorage 与 emulated os light（注入组合按 `theme` 字段派生）。

- [ ] **Step 3: 跑两层测试，确认按预期失败**

Run: render-smoke（Expected: `FAIL SideRailDisconnected: rail must offer the theme toggle`，其余 12 OK，exit 1）；`node scripts/screenshot.mjs 12-light`（Expected: `FAIL … expected data-theme 'light'` 或等价断言失败，exit 1）。
两失败都必须**因功能缺失**而非路径/语法错误——出现后者先修夹具。

---

### Task 2: GREEN——令牌分层 + antd 主题工厂 + 状态机 + 切换器 + 防闪脚本

**Files:**
- Modify: `webui/src/styles.css`（`:root` 暗色保持为默认 + 新增 `[data-theme='light']` 块；硬编码收编为 `--bg-console/--hover/--focus/--track`；`:focus-visible` 改 `var(--focus)`；仪表轨道改 `var(--track)`）
- Modify: `webui/src/theme.ts`（`buildTheme(mode: 'light'|'dark'): ThemeConfig`；暗色 = 现配置原样；亮色按 Global Constraints；`COLOR` 表补亮色状态值）
- Modify: `webui/src/App.tsx`（`themeMode` 状态机 + `matchMedia` 监听 + effect 写 `document.documentElement.dataset.theme` + `ConfigProvider theme={buildTheme(resolved)}`）
- Modify: `webui/src/app-context.ts`（+`themeMode: 'light'|'dark'`、`setThemeMode: (m) => void`；默认 `'dark'`/noop）
- Modify: `webui/src/components/SideRail.tsx`（底部行 language 之后插入图标切换器，`SunOutlined`/`MoonOutlined`，点击 = 切到**相反**主题并写 localStorage）
- Modify: `webui/src/i18n/translations.ts`（+2 key）
- Modify: `webui/index.html`（head 内联脚本：读 localStorage/matchMedia 写 `data-theme`，位于模块脚本之前）

**Interfaces:**
- Consumes: Task 1 的 shot 断言与冒烟断言（本任务使其转绿）。
- Produces: `buildTheme(mode)`；`AppContextValue.themeMode/setThemeMode`；`document.documentElement.dataset.theme` 恒等于解析结果；`localStorage['bpi-vif-manager-theme']`。

- [ ] **Step 1: styles.css——变量分层与硬编码收编**

按 Global Constraints：`:root` 保留全部暗色值并新增 `--bg-console/--hover/--focus/--track`；新增 `[data-theme='light']` 块（亮色全表 + 墨级状态色 + `--accent-ink`）；替换硬编码点（控制台底、悬停、滚动条两色、`:focus-visible`、`.meter__seg` 轨道、`.rail--lit` 光晕保留琥珀字面值——两主题同效）。选择器保持单类，`[data-theme='light']` 块置于 `:root` 之后以同特异性覆盖。

- [ ] **Step 2: theme.ts——`buildTheme(mode)` 工厂**

暗色分支 = 现有 `themeConfig` 原样（重命名为暗色配置）；亮色分支按 Global Constraints（`defaultAlgorithm` + 亮 token + 组件级）。导出 `buildTheme` 与 `type ThemeMode`。

- [ ] **Step 3: App 状态机 + context + 切换器 + i18n + 内联脚本**

- App：`resolveThemeMode()` 逻辑（localStorage 读取 try/catch → 无值取 `matchMedia('(prefers-color-scheme: light)').matches`；`matchMedia` 监听器仅在无显式值时更新状态）；effect 写 `dataset.theme`；`ConfigProvider theme={buildTheme(themeMode)}`。
- `setThemeMode(m)`：写 state + `localStorage.setItem('bpi-vif-manager-theme', m)`。
- SideRail 底部：`<Select …language />` 之后插入 `<button class="theme-toggle" aria-label={t(themeMode==='light' ? 'theme_dark' : 'theme_light')}>`（图标随 mode：dark→Sun，light→Moon），onClick 切反。
- i18n 两 key（值见 Global Constraints）。
- `index.html` head 内联脚本（不依赖任何 bundle）：
  `try{var t=localStorage.getItem('bpi-vif-manager-theme');if(t!=='light'&&t!=='dark')t=matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';document.documentElement.dataset.theme=t}catch(e){document.documentElement.dataset.theme='dark'}`

- [ ] **Step 4: 冒烟转绿**

esbuild 打包 + 跑 render-smoke（冒烟直接从源码打包，不需要静态同步）。Expected: 13 用例全 OK（含 `Switch to light theme` 断言）、exit 0。

- [ ] **Step 5: typecheck + 构建 + 同步**

`typecheck` → `build` → 仓库根同步 + `Compare-Object` 无输出（截图探针读的是 8765 的 static，必须先同步）。Expected: 全绿。

- [ ] **Step 6: 截图探针转绿**

`node scripts/screenshot.mjs` 跑 12–15 四张（或全矩阵）。Expected: 四张 OK（`data-theme` 三分支断言全过）、exit 0。

---

### Task 3: 主题感知验收——像素审计 + 对比度 + 防闪 + 硬编码清零

**Files:**
- Verify: `webui/shots/*.png`（像素审计脚本，内联 python 即可）
- Verify: `webui/dist/index.html`（内联脚本 grep）
- 可能微调: `webui/src/theme.ts` / `styles.css`（对比度不达标时调值——spec §5 已预算全部 ≥4.5，首跑应过）

**Interfaces:**
- Consumes: Task 2 的实现与 15 张截图。
- Produces: 双期望像素审计结论 + WCAG 计算表 + 硬编码清零证据。

- [ ] **Step 1: 像素审计改双主题期望并全量跑**

按主题分支断言：
- 暗色 shot（01–11 中的暗色张）：`white_frac < 0.02`、`console == (16,22,28)`、amber>250、dark>0.45（现值不变）；
- 浅色 shot（12/13/14）：`console == (255,255,255)`、浅底占比（`r,g,b 均 ≥200` 的像素）> 0.35、**深色文字像素**（`max(r,g,b) < 80`）> 0.01、amber>250；
- shot15（显式 dark + OS light）：按暗色期望（证明覆盖生效）。
Expected: 15 张全 PASS；任一 FAIL → 回 Task 2 对应层修（先查是 antd 层还是变量层）。

- [ ] **Step 2: 程序化对比度（WCAG 2.1 公式）**

内联 python 计算：`(text, #F6F8FA)、(text-dim, #F6F8FA)、(ok/warn/bad, #F6F8FA)、(accent-ink, #E7ECF0)` 比值；正文/状态 ≥4.5、焦点环 ≥3。
Expected: 全部达标（spec §5 数值已预算）；不达标 → 调 `theme.ts/styles.css` 对应值 → 重跑本步与 Step 1。

- [ ] **Step 3: 防闪脚本与硬编码清零**

- `Select-String -Path webui\dist\index.html -Pattern 'data-theme'` → 命中内联脚本；
- `grep -nE '#[0-9a-fA-F]{3,8}\b|rgba\(' webui/src/styles.css` → 允许仅出现在 `:root`、`[data-theme='light']` 两个令牌块与 `.rail--lit` 琥珀光晕内；`grep -rn '#[0-9a-f]' webui/src --include='*.tsx'` → 组件零字面色（`theme.ts` 除外，它是令牌定义处）。
Expected: 两条 grep 检查通过。

- [ ] **Step 4: 键盘契约回归**

`node scripts/screenshot.mjs 01-disconnected`（键盘探针在 shot01）。Expected: `[kbd]` 三行输出与既有契约一致（Tab 前 6 站不变、ArrowDown/Up、Enter 折叠）、exit 0。

---

### Task 4: 全量回归门禁 + 交付

**Files:**
- Verify: 全矩阵 15 张、render-smoke、pytest、静态同步

- [ ] **Step 1: 全量门禁**

`typecheck`+`build`（webui）→ render-smoke 13/13 → 仓库根 `python -m pytest tests/ -q`（Expected: **283 passed**，本次不碰 Python，失败即误伤）→ 同步 + `Compare-Object` 无输出。

- [ ] **Step 2: 全矩阵 + 像素审计终跑**

`node scripts/screenshot.mjs`（15 张，含键盘/空态/窄屏/中文/浮层/live/断连流/主题四探针全断言）→ 双主题像素审计。
Expected: 15/15 + 审计全 PASS；任一 FAIL 回对应任务修复后重跑本步。

- [ ] **Step 3: 三分支行为终验（活体）**

CDP 或截图断言复核：存 light → light；存 dark + OS light → dark；清存储 + OS light → light（shot12/15/14 已覆盖，此处核对三张图的 `data-theme` 断言输出行齐全）。

- [ ] **Step 4: diff 自查 + 交付**

`git status --short` 确认改动只落 `webui/src/**`、`webui/index.html`、`webui/scripts/**`、`webui/shots/**`、`webui/dist/**`、`webapp/static/**`、`docs/superpowers/{specs,plans}/2026-12-08-*`；**无任何 git 提交**。把白天/暗色对照截图（至少 12、15 两张）与设计文档呈现给使用者目检。
