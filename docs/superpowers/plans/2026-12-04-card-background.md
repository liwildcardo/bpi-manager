# 卡片与背景区分 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **修订 R2（2026-12-04）**：面板色 `#5EC8CE` → `#F0F2F5`——用户首轮实机反馈"和整体不搭"，整页效果图对比后选定 B（纯中性灰）；机制与其余步骤不变。R1 执行记录见 `.superpowers/sdd/2026-12-04-card-background/progress.md`。行号引用已按 R1 实际落位更正（87→89、95→98），antd 版本按实装 5.29.3 更正。

**Goal:** 全站卡片改为白底 + 无外边框 + 轻阴影，中间内容面板改为中性浅灰 `#F0F2F5`，让卡片与背景明确区分且面板与整体页面协调。

**Architecture:** 只改 `webui/src/App.tsx` 两处：给根 `ConfigProvider` 加 `card={{ style: ... }}` 全局样式（antd 实装 5.29.3 的 Card 会把 `card.style` 合并进每张卡片根元素的 inline style，优先级高于 `.ant-card-bordered` 类的边框，而标题分隔线在子元素上不受影响），并把包住 `Tabs` 的内容面板 div 背景改为 `#F0F2F5`。构建产物 `webui/dist` 按项目惯例同步到 `src/bpi_vif_manager/webapp/static`（`packaging/build_dist_package.py` 会校验两者一致）。

**Tech Stack:** React 18 + TypeScript + antd ^5.22.2（实装 5.29.3）+ Vite 5；Node/pnpm 构建

**Spec:** `docs/superpowers/specs/2026-12-04-card-background-design.md`（计划从 spec 出发，执行者两份都要读）

## Global Constraints

- 面板背景色精确为 `#F0F2F5`（spec R2 选定色；R1 曾为 `#5EC8CE`，勿改回）。
- 卡片保持 antd 默认白底（`colorBgContainer` = `#ffffff`），不改卡片背景色。
- 只修改 `webui/src/App.tsx`；禁止新建全局 CSS 文件；禁止给单个 `<Card>` 加 `style` / `bordered` prop（spec 明确排除方案二、三）。
- `HeaderBar`、`LogPanel`、最外层 `Layout`（背景 `#f0f2f5`）的颜色不动。
- 阴影值固定为 `0 1px 3px rgba(0,0,0,0.14)`；若目视觉得过重/过轻，builder 可在透明度 0.10–0.18 内微调，最终值写进提交信息。
- 构建（cwd = `webui/`）：`pnpm build`（= `tsc --noEmit && vite build`），必须零错误。本机 `node`/`pnpm` 不在 PATH，用打包运行时调用：
  ```powershell
  $env:PATH = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin;$env:PATH"
  $node = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
  $pnpm = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs"
  & $node $pnpm build
  ```
- 静态同步：构建后把 `webui/dist/*` 覆盖到 `src/bpi_vif_manager/webapp/static/`；`webapp/static/index.html` 必须与 `webui/dist/index.html` 字节一致；**删除 static 中不再被 index.html 引用的旧 hash 资源**（`Copy-Item` 只增不删；`check_static_sync` 只比对 index.html，多余文件是打包盲区）。
- git：`webui/` 与 `src/bpi_vif_manager/webapp/` 整目录目前未入库——**不要** `git add webui/` 或 `webapp/`；仓库还有大量与本任务无关的未提交改动，一律不动，禁止 `git add -A`。提交只含 docs 文件。
- 目视验证起服务（仓库根目录）：`PYTHONPATH=src` + `.build-venv\Scripts\python.exe -m bpi_vif_manager.webapp.launcher --no-browser`（已实测 import 通过；默认端口 8765，占用自增，URL 在 stdout 第一行 `BPi VIF Manager Web running at ...`）。

## Review Focus

以下各项是 spec 隐含、但没有任何自动化测试覆盖的失败模式，由 Step 6 的目视/DOM 检查承担；Step 5 的产物断言先兜住"改动没进构建"这一层。

1. `card.style` 全局注入未生效（机制虽经 antd 实装 5.29.3 源码核实并经两轮评审独立复核，仍需实机确认）→ Step 6 检查 1：四个页签所有卡片为白底、无灰色外边框、有轻阴影。
2. 误伤标题分隔线（外边框与标题线在 antd 里紧耦合，这正是弃用 theme token 的原因）→ Step 6 检查 2：每张卡标题下仍有一条浅灰分隔线。
3. 卡片自带 `style` 被全局配置覆盖（`SimPanel` 用 `style={{ marginTop: 12 }}`；antd 是 `Object.assign` 合并，应保留）→ Step 6 检查 3：有线页 Business Simulation 卡与其他卡片间距正常、上边距未丢（注：R1 曾误写为"无线页"，SimPanel 实际在 WiredTab.tsx:261）。
4. 浅灰背景上的裸元素对比度不足（Tabs 标签与激活条、刷新按钮、卡片外文字）→ Step 6 检查 4：逐页签确认可读。
5. 内容区外的元素被波及（页头/日志区/外层 Layout）→ Step 6 检查 5：页头与日志区仍为白色、最外层仍为 `#f0f2f5`。

---

### Task 1: 全局卡片样式与浅灰内容面板

**Files:**
- Modify: `webui/src/App.tsx:89`（根 `ConfigProvider`）
- Modify: `webui/src/App.tsx:98`（内容面板 div 背景）
- Docs: `docs/superpowers/specs/2026-12-04-card-background-design.md`、`docs/superpowers/plans/2026-12-04-card-background.md`

**Interfaces:**
- Consumes: 无（本任务不依赖其他任务的产出）。
- Produces: 全局视觉契约——所有 `<Card>`：白底、根元素 `border: none`、阴影 `0 1px 3px rgba(0,0,0,0.14)`；包住 Tabs 的内容面板背景 `#F0F2F5`；页头/日志区/外层 Layout 不变。后续任务（若有）依赖此视觉状态，不需再改 `App.tsx`。

- [ ] **Step 1: 改 ConfigProvider，注入全局卡片样式**

`webui/src/App.tsx` 第 89 行，给 `ConfigProvider` 增加 `card` prop（与 `locale` 并列）：

```tsx
<ConfigProvider
  locale={lang === 'zh' ? zhCN : enUS}
  card={{ style: { border: 'none', boxShadow: '0 1px 3px rgba(0,0,0,0.14)' } }}
>
```

不写别的：`Card` 组件会把 `card.style` 合并进每张卡片根元素（`mergedStyle = {...card?.style, ...style}`），inline 优先级高于 `.ant-card-bordered` 类，外边框消失；标题分隔线在子元素 `.ant-card-head` 上，不受影响。

- [ ] **Step 2: 内容面板背景改中性浅灰**

同文件第 98 行，`Layout.Content` 内层包住 `Tabs` 的那个 div：

```tsx
background: '#F0F2F5',   // R2 修订（R1 曾为 '#5EC8CE'，更早为 '#fff'）
```

页头（`HeaderBar` 第 124 行 `#fff`）、日志区（`LogPanel` 第 34/66 行）、外层 `Layout`（第 93 行 `#f0f2f5`）一律不动。

- [ ] **Step 3: 构建（类型检查 + 打包）**

Run（cwd = `webui/`）：

```powershell
$env:PATH = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin;$env:PATH"
$node = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
$pnpm = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs"
& $node $pnpm build
```

Expected: tsc 零错误、vite build 成功、`webui/dist/index.html` 与 `webui/dist/assets/*.js|css` 生成。失败则修到通过为止（只许改 `App.tsx` 的类型问题，不许引入新依赖）。

- [ ] **Step 4: 断言新样式进了构建产物**

Run（cwd = 仓库根）：

```powershell
Select-String -Path "webui\dist\assets\*.js","webui\dist\assets\*.css" -Pattern "F0F2F5" -SimpleMatch -Quiet
Select-String -Path "webui\dist\assets\*.js" -Pattern '0 1px 3px rgba(0,0,0,0.14)' -SimpleMatch -Quiet
(-not (Select-String -Path "webui\dist\assets\*.js" -Pattern "5EC8CE" -SimpleMatch -Quiet))   # 旧色应已消失
```

Expected: 前两条输出 `True`、第三条（旧青绿已移除）也为 `True`（PowerShell `Select-String` 默认不区分大小写；`-SimpleMatch` 按字面匹配，括号/点号不会被当正则）。任一不符 → Step 1/2 的改动没进构建，回到对应 Step。

- [ ] **Step 5: 同步构建产物到后端静态目录**

Run（仓库根）：

```powershell
Copy-Item -Recurse -Force webui\dist\* src\bpi_vif_manager\webapp\static\
Compare-Object (Get-Content webui\dist\index.html) (Get-Content src\bpi_vif_manager\webapp\static\index.html)
Get-ChildItem src\bpi_vif_manager\webapp\static\assets -Name   # 应只剩 index 引用的新 hash 文件；旧 hash 删除
```

Expected: `Compare-Object` 无输出（两文件一致；`build_dist_package.py` 的 `check_static_sync` 按字节比对 index.html），assets 目录与 `webui/dist/assets` 文件清单一致。

- [ ] **Step 6: 目视验证（Review Focus 1–5）**

启动本地服务（后台运行，保留进程）：

```powershell
$env:PYTHONPATH = "<仓库根>\src"
.build-venv\Scripts\python.exe -m bpi_vif_manager.webapp.launcher --no-browser
```

从 stdout 取 URL（默认 `http://127.0.0.1:8765`），按顺序检查（R1 经验：小字体截图易误读，优先用 CDP DOM 测量计算样式，截图作辅助）：

1. 系统/无线/有线/抓包四个页签的卡片：白底、无灰色外边框、有轻阴影（贴住卡片边看，与浅灰背景的分界清晰）；
2. 每张卡标题下仍有一条浅灰分隔线；
3. 有线页 Business Simulation 卡与其他卡片间距正常、上边距未丢；
4. 标签栏、右上角刷新按钮、卡片外的文字在浅灰背景上可读；
5. 页头与日志区仍为白色、最外层仍为 `#f0f2f5`，面板与整体协调。

subagent 执行时：把 URL 与这 5 条清单回报给主会话，由主会话转交人工确认；人工反馈任何一条不过 → 回到 Step 1/2 修正，重跑 Step 3–6。全部通过后结束服务进程。

- [ ] **Step 7: 提交文档**

```bash
git add docs/superpowers/specs/2026-12-04-card-background-design.md docs/superpowers/plans/2026-12-04-card-background.md
git commit -m "docs: revise panel color to neutral #F0F2F5 (R2) and correct doc accuracy"
```

只提交这两份 docs：`webui/` 按仓库现状保持未入库，不纳入本次提交。
