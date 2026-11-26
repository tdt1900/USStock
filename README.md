# USStock — 美股护城河高弹性核心池 · 日度风控与 thinkorswim 波段工作台

专为**使用 `thinkorswim` (ToS) 交易终端、聚焦高流动性护城河龙头（`ADR20% ≥ 2.2%`）、在极端高波动行情下通过日复盘快速推进「无风险持仓（Free Roll）」的个人波段交易者**打造的全栈量化与复盘工作区。

## 核心实战特性

* **持仓风控优先（At-Risk vs Risk-Free Free Roll）**：日复盘置顶检查 `data/positions.json`（支持手改或一键导入 ToS `Account Statement.csv`），监控 `3.0%` 未推保本总在险敞口（`Open Heat`）；浮盈达 `+2.0R~2.5R` 自动生成**卖出 1/2 锁利 + 余仓移至保本**指令，进入零风险顺势持仓。
* **双层高弹性护城河股票池**：清退纯概念壳股与弱周期股，聚焦 `CORE_MOAT`（宽护城河行业寡头）与 `EMERGING_MOAT`（高壁垒成长新贵），统一执行 `ADR20% ≥ 2.2%` 与 `20日均成交额 ≥ $80M` 硬门槛。
* **`thinkorswim` (ToS) 原生闭环**：离线暗黑看板自带 **「📋 一键复制 ToS 订单」** 按钮（直接粘贴进 ToS `Paste Order` / `1st Triggers OCO`），并附赠同口径 `tos/USStock_Swing_HUD.ts` 主图指标与 `tos_watchlist.txt` 导出。
* **真门禁与路径感知回测**：`validate_review.py` 数值化卡点九大风控红线；`eval_swing.py` 逐日模拟真实盘中止损与 `+2.0R` 推保本路径；`journal_review.py` 支持同一笔交易多批次止盈合并核算。

## 对话触发指令速查

| 交易场景 | 示例说法 | 对应 Skill / 脚本 |
| :--- | :--- | :--- |
| **每日收盘复盘（审老仓 + 扫龙头 + ToS 看板）** | 做今天的盘后复盘、看看手上的票明天走还是留 | [us-swing-review](.agents/skills/us-swing-review/SKILL.md) |
| **同步 thinkorswim 导出持仓 CSV** | 把这份 ToS AccountStatement.csv 同步到持仓里 | `sync_tos_csv.py` |
| **单股深度诊断 & ToS OCO 条件单生成** | 诊断一下 SPOT，给出 ToS 括号条件单参数 | `stock_deep_dive.py` |
| **美股盘前极速体检 & 真量 EP 雷达** | 美股盘前预览、看看持仓和 Focus List 盘前承接 | [us-premarket-preview](.agents/skills/us-premarket-preview/SKILL.md) |
| **周末复盘 & 下周财报事件地图** | 美股周复盘、本周错过的牛股与下周财报日历 | [us-weekly-review](.agents/skills/us-weekly-review/SKILL.md) |
| **更新护城河高弹性 Top 100 股票池** | 更新 Top 100 护城河股票池 | `build_universe.py` |
| **多批次分批止盈日志复盘 & 一键体检** | 复盘我的交易日志、跑一下系统体检 | `journal_review.py` / `check_all.py` |

## 目录结构

```text
USStock/
├── .agents/
│   ├── rules/us-swing-html-preview.md        # Antigravity HTML Artifact 侧栏直接预览规范
│   └── skills/
│       ├── us-swing-review/                  # 核心日复盘、持仓状态机、ToS订单、回测与体检 Skill
│       ├── us-premarket-preview/             # 锚定16:00昨收的盘前持仓体检与真量 EP 雷达 Skill
│       └── us-weekly-review/                 # 周末复盘、错失牛股与财报事件地图 Skill
├── tos/
│   ├── USStock_Swing_HUD.ts                  # thinkorswim 主图均线 + ADR/RVOL/+2R保本 HUD + RS蓝点脚本
│   └── README_TOS.md                         # ToS 导入指标、粘贴 OCO 条件单与导出 CSV 指南
├── schemas/daily-review.schema.json          # SSOT v1.1 每日复盘 JSON Schema
├── data/
│   ├── positions.json                        # 个人极简持仓与风控阀门配置（支持手改与 ToS CSV 同步）
│   ├── universe_config.json                  # 双层护城河核心候选池 (ADR ≥ 2.2%, DVol ≥ $80M)
│   ├── themes_config.json                    # 18 大高流动性主线映射表（带小样本保护）
│   ├── daily/YYYY-MM-DD.json                 # 每日复盘唯一真相源（SSOT v1.1）
│   └── backtest/history.json                 # T+3/T+5/T+10 路径感知回测历史
├── docs/回测优化台账.md                        # 含 +2R 保本转化率与路径实现均R的回测台账
├── reports/                                  # 离线自包含暗黑 HTML 工作台（带一键复制 ToS 按钮）
├── journals/                                 # 支持分批止盈合并核算的实盘交易日志 CSV
└── tests/                                    # 离线全链路单元测试套件
```
