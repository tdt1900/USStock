---
name: us-weekly-review
description: >-
  US Top-100 weekly swing trading review, missed winners post-analysis, weekly RS leaders,
  and next-week earnings/macro event map.
  Use when the user asks for 美股周复盘、周末复盘、本周主线总结、错过的牛股、
  下周事件地图、下周财报日历, or weekly swing preparation.
---

# 美股周末深度复盘与下周事件地图（Weekly Review & Event Map）

本 Skill 用于每周收盘后（周五晚/周末）做全周结构复盘、错失牛股归因、周线 RS 筛选与下周宏观/财报事件地图梳理，归档至 `weekly/YYYY-MM-DD-us-weekly-review.md`。

## 标准执行流程

1. **运行周度量化扫描与下周财报日历脚本**：
   ```bash
   .venv/bin/python .agents/skills/us-weekly-review/scripts/weekly_scan.py
   ```
   脚本输出：
   - **大盘周线结构**（`SPY / QQQ / IWM` 本周涨跌、20日涨跌、均线位置）。
   - **本周 21 大题材/主线强弱排名**（看资金一周内从哪里流向哪里）。
   - **本周错过的 Top 10 大牛股（Post-Analysis）**：按 5 日涨幅排序，自动标注哪些进入了本周复盘 Focus List、哪些漏掉了，帮助反哺选股盲区。
   - **周线级 RS 领涨备选池**（兼顾 RS 创新高与低乖离，为下周做准备）。
   - **未来 10 天 Top 100 重点财报日历**（按题材分组，提前预警持仓避雷与同题材 Sympathy Move 联动机会）。

2. **结合回测台账与交易日志**：
   - 读取 `docs/回测优化台账.md` 汇总本周复盘裁量的实证胜率。
   - 如用户维护了交易日志 CSV，顺手跑 `journal_review.py` 纳入周报。

3. **检索下周重大宏观事件地图（Agent 必做）**：
   - 使用 `search_web` 检索下周美股重大宏观日程（FOMC 利率决议/纪要、CPI、PCE、非农就业、ISM PMI、美联储官员讲话、重大科技发布会/FDA PDUFA 日），判断哪些事件可能改写大盘红绿灯或主线排序。

4. **输出并归档周报**：
   - 保存完整周报至 `weekly/YYYY-MM-DD-us-weekly-review.md`，在聊天中给出下周最核心的 3 条主线与 3 个事件节点。
