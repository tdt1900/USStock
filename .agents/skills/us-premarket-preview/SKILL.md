---
name: us-premarket-preview
description: >-
  US stock premarket fast briefing, Open Positions premarket stop/Free-Roll check, and Episodic Pivot (EP) gap radar.
  Use when the user asks for 美股盘前、盘前预览、极速盘前、盘前EP雷达、手上的票盘前怎么样、开盘盯什么、
  隔夜期货、昨日Focus List盘前承接, or premarket gap-up/gap-down catalyst checks.
---

# 美股盘前极速预览 · 持仓体检与真量 EP 跳空雷达

专用于美股开盘前 5 分钟极速决策，严格锚定上一交易日 `16:00 ET` 常规盘收盘价。

## 标准执行流程
1. **运行盘前扫描并落盘 `data/premarket/YYYY-MM-DD.json`**（可选加 `--notify` 触发飞书告警）：
   ```bash
   .venv/bin/python scripts/premarket.py
   ```
2. **检索隔夜重磅催化（Agent 必做）**：使用 `search_web` 核查 EP 跳空核心股的隔夜财报与当日美东 8:30 宏观数据。
3. **简洁交付**：输出 4 个紧凑区块（持仓盘前指令 / 隔夜期货定调 / Focus List 承接与真量 EP / 开盘 15 分钟 ToS 核对清单）+ Portal 链接（`https://23.94.70.80:8444/premarket`）。
