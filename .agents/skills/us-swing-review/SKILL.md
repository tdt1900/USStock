---
name: us-swing-review
description: >-
  US Core Moat & High-ADR (>=2.2%) tactical swing trading, daily position Free-Roll verdict,
  and thinkorswim (ToS) order workbench. Use this skill whenever the user asks to run daily
  US stock review, decide whether to hold/sell/scale-out current positions, sync thinkorswim
  Account Statement CSV, scan Core/Emerging Moat leaders for swing setups, deep-dive a ticker
  with ToS 1st-Triggers-OCO orders, update the Top-100 universe, or review multi-lot trade journals.
---

# 美股护城河高弹性核心池 · 日度风控与 ToS 波段工作台 Skill

本 Skill 专为**使用 `thinkorswim` (ToS)、偏好高流动性护城河龙头（`ADR20% ≥ 2.2%`）、在极端行情下通过日复盘推进「无风险持仓（Free Roll）」的个人波段交易者**打造。

完整实战规则参考：[trading_playbook.md](./references/trading_playbook.md)；门禁枚举与硬红线速查见：[RUBRIC-QUICKREF.md](./references/RUBRIC-QUICKREF.md)；ToS 脚本与粘贴下单说明见：[README_TOS.md](../../../tos/README_TOS.md)。

> **执行环境约定**：所有脚本均在工作区根目录 `/Users/Sam_1/Documents/AI/USStock` 下运行：
> `.venv/bin/python .agents/skills/us-swing-review/scripts/<script>.py ...`

---

## 对话触发场景与标准执行流程

### 场景 A：每日盘后复盘（先审手上持仓去留，再看核心龙头机会）
触发词示例：「做今天的盘后复盘」「看看手上的票明天怎么处理，顺便扫一下机会」。

0. **（可选）同步 thinkorswim 最新持仓 CSV**：
   若用户提供了从 ToS `Monitor -> Account Statement` 导出的 CSV：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/sync_tos_csv.py <path_to_tos_csv>
   ```
   日常也可直接读取/维护极简持仓文件 `data/positions.json`（仅需 `symbol`, `shares`, `entryPrice`, `stopPrice`）。
1. **评估账户 Open Heat 与手上持仓去留裁决**：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/position_manager.py
   ```
   区分 **🔴 有风险仓位（`stopPrice < entryPrice`）** 与 **🟢 无风险底仓（`stopPrice >= entryPrice`）**，检查账户未推保本总在险敞口是否 `≤ 3.0%`，并对浮盈 `≥ +2.0R` 的仓位给出**减半锁利 + 止损移至保本**的 ToS 指令。
2. **大盘与市场宽度评估（自上而下）**：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/market_regime.py
   ```
3. **护城河高弹性核心池扫描（`CORE_MOAT / EMERGING_MOAT` · `ADR ≥ 2.2%`）**：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/stock_scanner.py --top 15
   ```
4. **生成 SSOT v1.1 日复盘草稿（自动绑定持仓体检与 ToS 条件单）**：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/build_daily_draft.py
   ```
5. **催化消息核验与 SSOT JSON 完善（Agent 必做）**：
   使用 `search_web` 检索聚焦股与异动股的最新财报、业绩指引、FDA/监管事件；严格对照 [RUBRIC-QUICKREF.md](./references/RUBRIC-QUICKREF.md) 完善 `data/daily/YYYY-MM-DD.json`。
6. **硬门禁校验、渲染离线看板（含一键复制 ToS 按钮）并注册 Antigravity 直接预览**：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/validate_review.py data/daily/YYYY-MM-DD.json
   .venv/bin/python .agents/skills/us-swing-review/scripts/render_html.py data/daily/YYYY-MM-DD.json --artifact-out data/cache/preview_YYYY-MM-DD.html
   .venv/bin/python .agents/skills/us-swing-review/scripts/eval_swing.py
   ```
   读取 `data/cache/preview_YYYY-MM-DD.html`，使用 `write_file` 写入 `<Artifact Directory Path>/us-swing-review-YYYY-MM-DD.html`（`UserFacing: true`），供用户在侧栏直接点击复制 ToS 订单。

---

### 场景 B：单只个股深度诊断 & thinkorswim `1st Triggers OCO` 填单方案
触发词示例：「看看 SPOT 现在能不能挂单」「诊断一下我手上的 NVDA 明天走还是留」。

1. 运行诊断脚本（默认读取 `data/positions.json` 的净值、剩余 Open Heat 与默认 `0.85%` 单笔风险，也可传参覆盖）：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/stock_deep_dive.py --symbol SPOT
   ```
2. 若该股已在 `positions.json` 持仓中，置顶输出**去留/减半推保本裁决**；若未持有，输出护城河梯队、65m 结构、下跌日抗跌度、AVWAP、财报倒计时及完整 **ToS `Paste Order` 主单与 OCO 止损/锁利腿指令**。

---

### 场景 C：更新高弹性护城河活跃 Top 100 股票池
```bash
.venv/bin/python .agents/skills/us-swing-review/scripts/build_universe.py
```
按 `Price ≥ $20`、`20日均成交额 ≥ $80M`、`ADR20% ≥ 2.2%` 从双层护城河核心池（`CORE_MOAT` + `EMERGING_MOAT`）中筛选并排序（可选加 `--check-fundamentals` 核查毛利率与增长质量）。

---

### 场景 D：多批次分批止盈交易日志复盘 / 系统体检
```bash
.venv/bin/python .agents/skills/us-swing-review/scripts/journal_review.py --file journals/trade_journal_template.csv
.venv/bin/python .agents/skills/us-swing-review/scripts/check_all.py
```

---

## 铁律检查清单（Agent 输出前自检）
- **持仓优先**：日复盘永远先回答“手上的票今天卖不卖、能不能推保本”，再谈新机会。
- **双阀门锁仓**：大盘 `RED` **或** 账户未推保本总在险敞口 `Open Heat ≥ 3.0%` 时，严禁推荐新开多头仓位。
- **高弹性真壁垒**：聚焦股统一要求 `ADR20% ≥ 2.2%` 且具备核心业务壁垒，拒绝无盈利纯概念妖股。
- **快锁利推保本**：浮盈达 `+2.0R ~ +2.5R` 立即卖出 `1/2` 并将余仓止损移至成本价，进入 **🟢 无风险顺势留仓（Free Roll）**。
