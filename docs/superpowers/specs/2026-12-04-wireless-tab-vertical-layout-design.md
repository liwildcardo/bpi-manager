# 虚拟无线客户端页 布局改版（上下堆叠） 设计文档

日期：2026-12-04
状态：待批准

## 1. 意图与背景

「虚拟无线客户端」标签页目前为左右两栏：左 35% 虚拟客户端表格卡，右 65% 扫描面板（内含扫描卡 + 关联/创建卡）。按用户要求改为**纯上下堆叠**，顺序体现操作流程：**扫描卡 → 关联/创建卡 → 虚拟客户端卡**，三张卡各占满整行，不再有任何左右关系。

## 2. 目标 / 非目标 / 反目标

**目标**
- 三卡上下排列、顺序如上，占满内容区整行宽度
- 改动最小化，不触碰任何功能逻辑

**非目标**
- 不改 API、i18n、任何组件的功能行为
- 不调整表格固定滚动高度（AP 表 300px、客户端表 360px）——全宽后如需调整另行提出

**反目标**
- 不拆散 ScanPanel 组件（否决的方案 B）
- 不引入新的布局机制（flex / antd Row 等），沿用现有 CSS grid

## 3. 备选方案

| 方案 | 描述 | 取舍 |
|------|------|------|
| A. 只改 WirelessTab 布局（**选定**） | 单列 grid + 调换 JSX 顺序，ScanPanel 整体在上 | 约 10 行、集中一处；「扫描 → 选 AP → 创建」工作流保持内聚 |
| B. 拆出关联卡、三卡平铺 | WirelessTab 显式渲染三张卡 | 顺序在父组件显式可见，但需改 ScanPanel 结构，视觉与 A 完全一致 |

选 A。理由：B 的唯一收益是布局顺序的显式性，代价是拆散工作流组件与更大的改动面，且两者视觉完全相同。

## 4. 实现设计

1. `webui/src/components/WirelessTab.tsx`：
   - `gridTemplateColumns` 由 `minmax(0, 35fr) minmax(0, 65fr)` 改为单列 `minmax(0, 1fr)`（保留 minmax(0, …) 防表格内容撑破轨道的既有写法）；
   - JSX 顺序调换为 `<ScanPanel />` 在前、`<ClientTable />` 在后——ScanPanel 内部本就是扫描卡在上、关联卡在下，恰好得到目标顺序；
   - `gap: 16` 保留（卡间距不变）；`alignItems: 'start'` 在单列下无实际影响（每行仅一项），保留或移除均可，实现时取其一、从简处理。
2. 注释更正（仅措辞，不动代码）：`WirelessTab.tsx` 头注释（"left 35% + right 65%"）、`ClientTable.tsx`（"Left side of the wireless tab"）、`ScanPanel.tsx`（"Right side of the wireless tab"）改为上下关系的描述。
3. `ClientTable.tsx` / `ScanPanel.tsx` 除头注释外**零代码改动**。

## 5. 验证

- `pnpm --dir webui typecheck`（即 `tsc --noEmit`）
- render-smoke：esbuild 打包后 `node scripts/render-smoke.cjs`，确认 WirelessTab 正常渲染
- 目检：三卡顺序为 扫描 → 关联/创建 → 虚拟客户端，均占满整行

## 6. 留给实现者

- 全宽后的视觉微调（表格滚动高度、行高、超宽表格可读性）不在本次范围；若实现中发现明显视觉问题，记录并反馈，不擅自扩大范围。
