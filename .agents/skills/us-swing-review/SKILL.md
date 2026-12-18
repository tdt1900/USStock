---
name: us-swing-review
description: >-
  US Core Moat & High-ADR (>=2.2%) tactical swing trading, daily position Free-Roll verdict,
  and thinkorswim (ToS) order workbench. Use this skill whenever the user asks to run daily
  US stock review, decide whether to hold/sell/scale-out current positions, sync thinkorswim
  Account Statement CSV, scan Core/Emerging Moat leaders for swing setups, deep-dive a ticker
  with ToS 1st-Triggers-OCO orders, update the Top-100 universe, or review multi-lot trade journals.
---

# 美股护城河高弹性核心池 · 日度风控与 ToS 波段工作台 Skill（v1.0）

完整实战规则见 [trading_playbook.md](./references/trading_playbook.md)；九大风控红线速查见 [RUBRIC-QUICKREF.md](./references/RUBRIC-QUICKREF.md)；ToS 指南见 [README_TOS.md](../../../tos/README_TOS.md)。

> **执行环境**：所有薄 CLI 均在根目录运行：`.venv/bin/python scripts/<script>.py ...`

## 场景 A：每日盘后复盘（先审手上持仓，再扫龙头机会）
1. **（可选）同步 ToS 持仓 CSV**：`.venv/bin/python scripts/sync_tos.py <csv_path>`（或直接在 Portal `/positions` 上传）。
2. **生成 SSOT v1.1 日复盘草稿**（自动计算大盘红绿灯、持仓 Free-Roll 裁决、核心池形态与 ToS OCO 订单）：
   ```bash
   .venv/bin/python scripts/daily_review.py --draft
   ```
3. **催化核验与 JSON 定版（Agent 必做）**：使用 `search_web` 核查聚焦股与异动股的最新财报/指引/监管消息，对照 `RUBRIC-QUICKREF.md` 完善 `data/daily/YYYY-MM-DD.json`。
4. **门禁校验、回测收口并同步上云（严禁生成离线 HTML）**：
   ```bash
   .venv/bin/python scripts/daily_review.py data/daily/YYYY-MM-DD.json --finalize
   bash deploy/deploy-vps.sh --host 23.94.70.80 --sync-data
   ```
   回复中输出简洁核心摘要 + Portal 链接（`https://23.94.70.80:8444/daily?date=YYYY-MM-DD`）。

## 场景 B：单股深度诊断 & ToS OCO 算仓
```bash
.venv/bin/python scripts/deep_dive.py --symbol SPOT
```
（也可在 Web Portal 顶栏输入代码或双击任意代码直接打开右侧诊断抽屉与交互式 ToS 算仓器。）

## 场景 C：更新 Top 100 护城河池 / 一键门禁体检
```bash
.venv/bin/python scripts/build_universe.py
.venv/bin/python scripts/check_all.py
```

## 铁律自检
- **持仓优先**：先回答“手上的票今天卖不卖、能不能推保本”，再谈新机会。
- **双阀门锁仓**：大盘 `RED` 或 `Open Heat ≥ 3.0%` 时严禁推荐新开有风险多头仓位。
- **快锁利推保本**：浮盈达 `+2.0R` 立即减半锁利并将余仓止损移至保本，进入无风险顺势持仓。
