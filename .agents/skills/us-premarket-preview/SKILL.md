---
name: us-premarket-preview
description: >-
  US stock premarket fast briefing, Open Positions premarket stop/Free-Roll check, and Episodic Pivot (EP) gap radar.
  Use when the user asks for 美股盘前、盘前预览、极速盘前、盘前EP雷达、手上的票盘前怎么样、开盘盯什么、
  隔夜期货、昨日Focus List盘前承接, or premarket gap-up/gap-down catalyst checks.
---

# 美股盘前极速预览 · 持仓体检与 EP 跳空雷达

本 Skill 专用于**美股常规盘开盘前（北京时间 20:30–21:30 / 夏令时 20:00–21:30）**的 5 分钟极速决策，严格锚定上一交易日 **`16:00 ET` 常规盘收盘价**（根除盘后价格混淆 Bug），优先检查 `data/positions.json` 手上持仓风控状态。

## 标准执行流程

1. **运行盘前极速扫描脚本**：
   ```bash
   .venv/bin/python .agents/skills/us-premarket-preview/scripts/premarket_scan.py
   ```
   脚本输出四大模块：
   - **0. 当前持仓盘前风控体检（最优先）**：读取 `data/positions.json`，核对盘前价是否跌破止损位，或是否跳空触及 `+2.0R` 减半推保本目标。
   - **1. 隔夜宏观与股指期货**：`ES=F`、`NQ=F`、`RTY=F`、`^VIX`、`^TNX`、`CL=F`、`GC=F`、`BTC-USD`。
   - **2. 昨日 Focus List 盘前承接**：对比 `16:00 ET` 昨收价与扩展时段累计成交量，提示保留或撤销 thinkorswim 条件单。
   - **3. Top 100 盘前 EP 跳空雷达**：检测 `|跳空| ≥ 4.0%` 且**盘后+盘前累计成交量 ≥ 10,000 股**的真异动标的（自动过滤百股畸形假跳空）。

2. **检索隔夜重磅催化（Agent 必做）**：
   - 使用 `search_web` 检索盘前跳空核心股的隔夜财报（是否 Beat & Raise）及当日美东 8:30 宏观数据。

3. **聊天极速交付（4 个紧凑区块）**：
   - **① 手上持仓盘前指令**（如有持仓：继续无风险持有 / 开盘减半推保本 / 破位警惕）。
   - **② 隔夜期货与情绪定调**。
   - **③ 昨日 Focus List 条件单去留 & 真量 EP 雷达**。
   - **④ 开盘前 15 分钟 thinkorswim 核对清单**。
