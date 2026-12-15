# 白天主题（Light Theme）设计文档

日期：2026-12-08
状态：待批准
前置：`2026-12-07-webui-front-panel-design.md`（本文件**撤销**其 §2 非目标"不做浅色主题/主题切换器：暗色是唯一主题"——该约束由使用者本次请求正式解除；其余非目标继续有效）

## 1. 意图与背景

暗色"设备前面板"已交付；使用者要求增加一个白天主题。身份锚点（琥珀强调、分段仪表、面板几何、IBM Plex、布局、动效）**全部保留**——变的只是表面：暗色是"面板在暗室发光"，白天版是"**面板在实验室日光下**"（阳极氧化铝冷灰调，刻意避开暖米色默认）。

## 2. 目标 / 非目标

**目标**
- 白天色板与暗色版一一对应，层级关系不变（app 底深于面板、面板深于 raised）。
- 切换行为（使用者已选定）：**默认跟随系统明暗并实时跟随；用户手动选择后固定为该选择（localStorage），侧栏随时可再切**。
- 正文/次级/状态文字在浅底全部满足 WCAG AA（≥4.5:1）；焦点环在浅底同样可见。
- 截图验收覆盖白天态；像素审计改为按主题双期望值。

**非目标**
- 不改字体、字号阶、布局、动效语义（本就令牌化）。
- 不做第三方主题市场/自定义调色板编辑器。
- 不改 favicon（深色面板图标在两套浏览器 chrome 下都成立）。
- 不引入任何新依赖；仍然完全离线。

**反目标**
- 暖米色 + 陶土色的"AI 味"浅色方案；浅色版不得退化成"随便一个白后台"——身份锚点（琥珀/仪表/几何）缺失即失败。

## 3. 约束

- antd 组件色由 JS 算法决定（`darkAlgorithm`/`defaultAlgorithm`），自绘部分由 CSS 变量决定——**两层必须同步切换**，否则出现黑白混搭。
- 现存硬编码色需收编为变量（控制台底 `#10161c`、hover `rgba(255,255,255,.04)`、滚动条、`theme.ts` 的输入框/行悬停/主按钮文字色）——本就是技术债，顺手清。
- 截图工具链（`screenshot.mjs` + 像素审计）当前按暗色硬编码期望值（console=(16,22,28)、white_frac<0.02），必须主题感知。
- 离线：无 CDN；主题状态仅存 localStorage。

## 4. 备选方案

| 方案 | 描述 | 取舍 |
|------|------|------|
| A. 双层切换（**选定**） | antd `defaultAlgorithm/darkAlgorithm` + `html[data-theme]` CSS 变量覆盖层，同一次状态驱动两层 | 正确且唯一站得住的机制；改动集中在 theme.ts/styles.css/App |
| B. 纯 CSS 变量换肤（不动 antd 算法） | 只覆盖 `:root` 变量 | antd 表格/输入/浮层仍按暗色算法渲染 → 黑白混搭，否决 |
| C. 两套完整样式表 | 复制整份 CSS 分主题维护 | 双倍维护成本、选择器漂移风险，否决 |

切换行为（方案 A 内的子决策，使用者已选）：**跟随系统 + 手动覆盖**。优先级：`localStorage['bpi-vif-manager-theme']` 显式值 > `prefers-color-scheme`；无显式值时监听 `matchMedia` 变化实时跟随，一旦用户手动选择即脱离跟随。

## 5. 设计令牌（白天版）

| 令牌 | 暗色（不变） | 白天 | 用途 |
|------|------|------|------|
| `--bg-app` | `#131A21` | `#E7ECF0` | 冷灰日光底 |
| `--bg-panel` | `#1A232C` | `#F6F8FA` | 面板面 |
| `--bg-raised` | `#212C37` | `#FFFFFF` | 表头/输入/表格 |
| `--bg-console` | `#10161C` | `#FFFFFF` | 日志纸带底（新增变量） |
| `--text` | `#DBE3EB` | `#1C2733` | 主文字 ≈14:1 |
| `--text-dim` | `#93A1AF` | `#5C6A78` | 次级 ≈5.6:1 |
| `--line` | `#2B3844` | `#D3DAE1` | 结构线 |
| `--amber` | `#F5A524` | `#F5A524` | **不变**：填充场景（按钮/LED/仪表段/激活条） |
| `--accent-ink` | （不需要，亮琥珀在暗底可见） | `#8A5A00` | 浅底上的焦点环/琥珀文字 |
| `--ok` | `#4FC08D` | `#1E7F58` | 墨级状态色（浅底 AA） |
| `--warn` | `#E9A13B` | `#A05E00` | 同上 |
| `--bad` | `#E46A6A` | `#C33D3D` | 同上 |
| `--hover` | `rgba(255,255,255,.04)` | `rgba(28,39,51,.05)` | 悬停层（新增变量） |

- antd 白天：`defaultAlgorithm` + `colorBgBase #F6F8FA`、`colorTextBase #1C2733`、`colorPrimary #F5A524`、`colorError #C33D3D`、`colorTextLightSolid #141B22`（琥珀底深字不变），组件级：Input/Select 底 `#FFFFFF`、Table 表头 `#EDF1F4`、行悬停 `#EFF3F6`。
- 焦点环：暗色用 `--amber`，白天用 `--accent-ink`（浅底上亮琥珀对比不足）。
- 段表轨道：暗 `--line-strong`，白天 `#D8DEE4`。

## 6. 行为规格

- 状态键：`localStorage['bpi-vif-manager-theme'] ∈ {'light','dark'}`；缺省 = 跟随系统。
- 生效方式：`App` 持有 `themeMode`，写入 `<html data-theme>`，同一状态喂给 `ConfigProvider theme`；`matchMedia('(prefers-color-scheme: light)')` 变化时，仅在无显式选择下跟随。
- 切换器：侧栏底部行（语言 Select 旁），`SunOutlined`/`MoonOutlined` 图标按钮，`aria-label` 中英（新增 i18n key `theme_light`/`theme_dark`——**共 2 个新 key**，中英成对）。
- 首屏无闪烁：`index.html` 内联一段极小脚本，在 React 挂载前按 localStorage/系统偏好写好 `data-theme`（避免暗→亮闪屏）。

## 7. 验收

1. `typecheck`/`build`/render-smoke（13 用例）/pytest（283）全绿。
2. 截图矩阵新增白天态（至少：白天已连接有数据、白天未连接），并用 CDP `Emulation.setEmulatedMedia` 验证"跟随系统"分支；像素审计按主题双期望（白天：console=`#FFFFFF`、浅底占比高、文字像素为深色）。
3. 对比度抽样：正文/次级/状态墨级色在 `#F6F8FA` 上 ≥4.5:1（程序化计算）。
4. 首屏无闪屏（内联脚本生效：`data-theme` 在首帧前就位）。
5. 键盘可达（切换器进 Tab 序）、reduced-motion 不回归。

## 8. 留给实施者

- 硬编码色收编的完整清单（以 grep `#[0-9a-f]{3,6}`/`rgba(` 于 `webui/src` 为准）。
- antd 组件级令牌的微调值（以截图目检 + 对比度抽样为准）。
- 截图工具的主题注入方式（localStorage 钉选 + `setEmulatedMedia`）。
