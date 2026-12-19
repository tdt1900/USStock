# USStock — 美股护城河高弹性核心池 · JSON SSOT 与 Web Portal 波段工作台

专为**使用 `thinkorswim` (ToS) 交易终端、聚焦高流动性护城河龙头（`ADR20% ≥ 2.2%`）、在极端高波动行情下通过日复盘快速推进「无风险持仓（Free Roll）」的个人波段交易者**打造的全栈量化与复盘工作区。

> **架构说明（v0.2）**：参考 `fuppan` 全面升级为 **JSON SSOT + FastAPI Web Portal** 架构，**已彻底废弃离线 `reports/*.html`**；支持在 VPS（`23.94.70.80:8444`）上以 `systemd + .venv + Caddy` 独立常驻运行。

## 核心实战特性

* **持仓风控优先（At-Risk vs Risk-Free Free Roll）**：日复盘置顶检查 `data/positions.json`（支持在 Web Portal `/positions` 页面直接增删改或一键上传 ToS `Account Statement.csv`），监控 `3.0%` 未推保本总在险敞口（`Open Heat`）；浮盈达 `+2.0R~2.5R` 自动生成**卖出 1/2 锁利 + 余仓移至保本**指令。
* **双层高弹性护城河股票池**：聚焦 `CORE_MOAT`（宽护城河行业寡头）与 `EMERGING_MOAT`（高壁垒成长新贵），统一执行 `ADR20% ≥ 2.2%` 与 `20日均成交额 ≥ $80M` 硬门槛（Portal `/universe` 支持按梯队/主线实时筛选）。
* **常驻暗黑金融终端 Web Portal**：`scripts/serve_portal.py` 直读 `data/` JSON 实时渲染，内置口令登录（30 天 HttpOnly 签名 Cookie）、股票代码全页联动高亮、**「📋 一键复制 ToS 订单」** 与 `tos_watchlist.txt` 导出。
* **真门禁与路径感知回测**：`validate_review.py` 数值化卡点九大风控红线；`eval_swing.py` 逐日模拟真实盘中止损与 `+2.0R` 推保本路径并在 `/backtest` 展示。

## 本地启动与 VPS 部署

```bash
# 本地启动 Web Portal（默认 http://127.0.0.1:8766）
.venv/bin/python scripts/serve_portal.py --port 8766

# 系统一键体检（ruff + McCabe + _eng_guard + 配置 + SSOT + 全量单测）
.venv/bin/python scripts/check_all.py

# 一键部署至 VPS（23.94.70.80:8444，与 fuppan :8443 隔离共存）
bash deploy/deploy-vps.sh --host 23.94.70.80 --sync-data
```

## 对话触发指令速查

| 交易场景 | 示例说法 | 对应 Skill / CLI / 页面 |
| :--- | :--- | :--- |
| **今日实盘作战台（严格 <5 只 + 状态机）** | 生成今日作战单、盘中盯盘刷新 | `scripts/battle.py` / Portal `/battle` |
| **每日收盘复盘（审老仓 + 扫龙头 + ToS 看板）** | 做今天的盘后复盘、看看手上的票明天走还是留 | [us-swing-review](.agents/skills/us-swing-review/SKILL.md) / `scripts/daily_review.py` / Portal `/daily` |
| **同步 thinkorswim 导出持仓 CSV** | 把这份 ToS AccountStatement.csv 同步到持仓里 | `scripts/sync_tos.py` / Portal `/positions` |
| **单股深度诊断 & ToS OCO 条件单生成** | 诊断一下 SPOT，给出 ToS 括号条件单参数 | `scripts/deep_dive.py` / 全局诊断抽屉 |
| **美股盘前极速体检 & 真量 EP 雷达** | 美股盘前预览、看看持仓和 Focus List 盘前承接 | [us-premarket-preview](.agents/skills/us-premarket-preview/SKILL.md) / `scripts/premarket.py` / Portal `/premarket` |
| **周末复盘 & 下周财报事件地图** | 美股周复盘、本周错过的牛股与下周财报日历 | [us-weekly-review](.agents/skills/us-weekly-review/SKILL.md) / `scripts/weekly.py` / Portal `/weekly` |
| **更新护城河高弹性 Top 100 股票池** | 更新 Top 100 护城河股票池 | `scripts/build_universe.py` / Portal `/universe` |
| **定时作业调度 & 系统一键体检** | 跑一下定时任务、跑一下系统体检 | `scripts/job_runner.py` / `scripts/check_all.py` |
