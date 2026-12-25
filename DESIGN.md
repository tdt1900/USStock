# DESIGN.md — USStock 量化终端设计规范（已固化）

本文件为 USStock Web Portal 的视觉与交互唯一规范。任何 UI 改动必须严格遵守以下 Token、结构与门禁约定，禁止回退至卡片堆叠、装饰 emoji 或未定义的色值。

## 1. 视觉定位与语义原则

- **定位**：OKX 风格的极黑高对比美股波段交易与 thinkorswim 下单工作台，桌面与移动端双端适配。
- **涨跌语义（美股标准）**：绿涨（`--up: #00B574`）、红跌（`--down: #F6465D`），仅用于价格涨跌、盈亏与市场强弱，严禁用于普通操作按钮或导航高亮。
- **主操作与交互色**：主按钮使用高对比纯白（`--cta-bg: #F5F6F8` / `--cta-ink: #07080A`），链接与焦点使用克制蓝（`--accent: #2D7BFF`），异常与风控预警使用琥珀金（`--warning: #F0B90B`）。
- **零装饰噪音**：禁止玻璃拟态（`backdrop-filter`）、发光阴影（`glow`）、大面积渐变、装饰性 emoji 与动画骨架屏。

## 2. 设计 Token（唯一真相源：`src/usstock/portal/ui_tokens.py`）

- **Surface**：`--bg-page: #07080A`、`--bg-panel: #111216`、`--bg-hover: #191B20`、`--bg-active: #22252C`
- **Line**：`--border: #23262E`、`--border-subtle: #181A20`、`--line-strong: #333844`
- **Text**：`--text-primary: #F5F6F8`、`--text-secondary: #8E929B`、`--text-tertiary: #6B707B`
- **Typography**：界面 `--font-ui`（`Inter` 系统栈），数值与代码 `--font-num`（`JetBrains Mono` 等宽 + `tabular-nums`）
- **Radii**：面板 `8px`（`--radius-panel`）、控件/输入框 `6px`（`--radius-control`）、标签 `4px`（`--radius-tag`）

## 3. 布局与组件铁律

- **桌面端（`>= 1080px`）**：
  - 48px 粘性顶栏（`.topbar-wrap`）+ 扁平 `.kpi-strip` 摘要条 + 双栏终端工作台（`.term-grid`：左侧 K 线主图 `360px` 与历史归档，右侧 Open Heat 阀门、作战单与自选池）。
  - K 线主图（`.agents/templates/portal/charts.js`）由 CSS 变量驱动，带右侧 Y 轴现价色块与双虚线十字准星，并通过 `ResizeObserver`（`requestAnimationFrame` 防抖）自适应重绘。
- **移动端（`<= 768px`）**：
  - 启用固定底部 5 栏主导航（`.mob-nav`：`总览 / 作战 / 复盘 / 台账 / 选股`），适配 `env(safe-area-inset-bottom)` 且页面底部留足内边距；小按钮通过 `::after` 扩展触控热区，零横向溢出。
- **表格规范**：
  - `thead th` **禁止使用 `position: sticky`**（防止在 `.tbl-wrap` 横向滚动容器内与首行数据重叠）；`section.panel` 不设 `overflow: hidden`。
  - 标的/名称/标签左对齐，所有数值列（`.num`）右对齐且等宽 `tabular-nums`。
- **无障碍与键盘**：全局保留 `:focus-visible` 焦点环，原生 `<button>` / `<a href>` 承接交互，弹窗/抽屉支持 `Escape` 关闭并恢复焦点。**严禁页面加载或切换时默认聚焦输入框**：禁止在任何模板中使用 HTML `autofocus` 属性，禁止在 `DOMContentLoaded` / `pageshow` 等页面初始化生命周期对 `<input>` / `<textarea>` / `<select>` 调用 `.focus()`（仅允许用户显式打开 `Cmd+K` 等弹窗时聚焦）。
