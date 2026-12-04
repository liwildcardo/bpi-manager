# 卡片与背景区分 — 设计文档

日期：2026-12-04
状态：待批准

## 意图与原因

系统信息页（以及全站）的卡片目前是白底，内容面板也是白底，两者只靠 antd 默认的 1px 浅灰边框（`#f0f0f0`）区分，视觉上"糊在一起"。用户希望卡片颜色与背景明确拉开差距，且整个应用统一处理。

## 目标

- 内容面板背景改为用户指定的青绿色 `#5EC8CE`，只铺中间内容面板（页头、标签栏、日志区保持原样）。
- 卡片保持纯白，去掉边框，加轻阴影，使白卡在青绿背景上清晰浮起。
- 一处改动覆盖全站 13 张 `<Card>`（系统、无线、有线、抓包页），新增卡片自动继承。

## 非目标 / 反目标

- 不改页头（HeaderBar）、日志面板（LogPanel）、最外层 Layout（`#f0f2f5`）的颜色。
- 不做深色模式。
- 不逐卡单独写 style（明确排除的方案二）。

## 约束

- antd `^5.22.2`，全局样式通过 `ConfigProvider` 配置（不用全局 CSS、不逐卡改 style）。
- 项目 src 下没有任何全局 CSS 文件，不做 CSS 覆盖（明确排除的方案三）。

## 方案（已选定）

| 方案 | 说明 | 结论 |
|------|------|------|
| 一：antd ConfigProvider 全局配置 | `ConfigProvider` 的 `card` 全局样式 + 改面板背景色 | **选定**：改动最少、覆盖最全、符合项目现状 |
| 二：逐卡加 style | 13 处重复代码，易漏 | 排除 |
| 三：全局 CSS 覆盖 | 绕开 antd 主题体系，与项目风格不一致 | 排除 |

选定理由：用户在浏览器对比效果图后确认了配色（青绿面板 + 白卡），并选择了方案一。

## 具体改动（builder 可直接执行）

1. `webui/src/App.tsx` 第 95 行：内容面板 `background: '#fff'` → `background: '#5EC8CE'`。
2. `webui/src/App.tsx` 第 87 行：给 `ConfigProvider` 加 `card` 全局配置，一次覆盖所有卡片：
   ```tsx
   card={{ style: { border: 'none', boxShadow: '0 1px 3px rgba(0,0,0,0.14)' } }}
   ```
   - **机制核实（antd 5.22.2 源码）**：`ConfigProvider` 把 `card` 放入 ConfigContext；`Card.js` 将 `card.style` 合并进每张卡片根元素的 inline style（`mergedStyle = {...card?.style, ...style}`），inline 优先级高于 `.ant-card-bordered` 类的 `border: 1px solid`，外边框消失；标题下的分隔线在子元素 `.ant-card-head` 上，不受影响。
   - **为何不用 `theme` token**：初版设计写的"token 去边框"不可行——卡片外边框与标题分隔线共用同一个 `colorBorderSecondary` token（设透明会连标题线一起干掉），且阴影只对 `bordered=false` 的卡片生效（`boxShadowTertiary`），antd 没有全局改 `bordered` 默认值的 token。改用 `card` 配置后两个问题同时解决，仍是一处全局改动。
3. 检查落在青绿背景上的元素对比度，必要时微调：
   - 标签栏（系统/无线/有线/抓包）文字与激活态
   - 右上角刷新按钮
   - 卡片外的说明文字
4. 验证：`pnpm --dir webui build`（tsc + vite build）通过；四个页面目视确认卡片与背景区分清晰。

## 留给 builder

- 阴影的具体强度、标签栏/按钮对比度是否需要微调，由 builder 根据视觉效果定，只要达到"卡片清晰浮起、文字可读"即可。
