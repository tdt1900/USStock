---
name: us-weekly-review
description: >-
  US Top-100 weekly swing trading review, missed winners post-analysis, weekly RS leaders,
  and next-week earnings/macro event map.
  Use when the user asks for 美股周复盘、周末复盘、本周主线总结、错过的牛股、
  下周事件地图、下周财报日历, or weekly swing preparation.
---

# 美股周末深度复盘与下周事件地图

## 标准执行流程
1. **运行周度扫描并落盘 `data/weekly/YYYY-MM-DD.json`**：
   ```bash
   .venv/bin/python scripts/weekly.py --with-earnings
   ```
2. **检索下周宏观事件（Agent 必做）**：使用 `search_web` 核查下周 FOMC / CPI / PCE / 非农 / ISM 等重磅日程并补充进 `data/weekly/YYYY-MM-DD.json`。
3. **交付**：回复下周最核心的 3 条主线、3 个关键事件节点与 Portal 链接（`https://23.94.70.80:8444/weekly`），严禁落地离线 HTML/MD 周报。
