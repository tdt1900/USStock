# AGENTS.md — USStock 仓库总纲（v1.0，所有 Agent 先读此文件）

美股护城河高弹性核心池（`ADR20% ≥ 2.2%`）波段复盘与 thinkorswim 工作台。

## 1. 真相源（SSOT）

| 内容 | 唯一真相源 | 派生物（禁止落地 `.html` / `.md` 离线报告） |
|---|---|---|
| 日复盘 | `data/daily/YYYY-MM-DD.json`（`schemas/daily-review.schema.json`） | Web Portal `/daily` |
| 盘前预览 | `data/premarket/YYYY-MM-DD.json` | Web Portal `/premarket` |
| 周复盘 | `data/weekly/YYYY-MM-DD.json` | Web Portal `/weekly` |
| 持仓 / 实盘账本 / 密钥 | `data/positions.json`、`data/journal/trades.json`、`data/secrets.json` | Web Portal `/positions`、`/journal`、`/settings` |
| 股票池 / 回测 / 作业审计 | `data/active_top100.json`、`data/backtest/history.json`、`data/usstock.db` | Web Portal `/universe`、`/backtest`、`/health` |
| UI 视觉与交互规范 | `DESIGN.md`、`src/usstock/portal/ui_tokens.py`、`src/usstock/portal/styles.py` | 全站 Portal 模板与 `charts.js` |

## 2. 目录职责

```text
AGENTS.md               # 本文件：跨工具总纲
.agents/rules/          # Web Portal 交付规范
.agents/skills/         # 纯 Markdown 业务 Skill（无 scripts/ 子目录，单文件 ≤12KB）
.agents/templates/      # Jinja2 暗黑金融终端模板（含全局个股诊断抽屉）
src/usstock/            # 唯一业务源码包：core / market / domain / portal（每模块 ≤500 行）
scripts/                # 极薄 CLI 入口（serve_portal / daily_review / premarket / weekly / deep_dive / job_runner / check_all）
deploy/                 # systemd + .venv + Caddy + timers（23.94.70.80:8444）
schemas/                # JSON Schema 契约
tos/                    # thinkorswim 主图 HUD 脚本与下单指南
tests/                  # 单元测试 + Portal 集成测试 + tests/fixtures/
```

## 3. 必跑门禁

```bash
.venv/bin/python scripts/check_all.py      # ruff + McCabe + _eng_guard + SSOT + 全量单测（零豁免）
```

## 4. 研发与交易铁律

1. **废弃离线 HTML**：严禁生成 `reports/*.html` 或离线 `.md` 报告，一切以 JSON SSOT 驱动 Web Portal 渲染。
2. **持仓优先 & 策略风控阀门**：`CLASSIC_MOAT` 模式严格遵守双阀门锁仓（大盘 `RED` 或 `Open Heat ≥ 3.0%` 时严禁推荐新开有风险多头仓位）；`BURST` 模式（默认 `SNIPER_EP` / `SNAPBACK_BURST`）允许在 `RED` 大盘下执行独立爆发狙击（`allowRegimeRed: true`），但仍受单策略 `maxOpenHeatPct` 与 `maxSlots` 槽位上限约束（且跳过常规财报/题材锁过滤）。
3. **单一业务层**：所有逻辑写入 `src/usstock/`，`scripts/` 只保留薄 CLI 入口；遵守 `_eng_guard.py` 零豁免门禁。
4. **VPS 同步**：本地完成日复盘 JSON 归档并过门禁后，运行 `bash deploy/deploy-vps.sh --host 23.94.70.80 --sync-data`（默认保护线上 `positions.json` / `secrets.json` / `trades.json` 不被覆盖）。
5. **UI 视觉固化**：任何前端模板或样式改动必须先读根目录 `DESIGN.md`，严禁修改核心 OKX 极黑 Token 语义，严禁引入 `backdrop-filter`、装饰 emoji、`thead th` `position: sticky`，以及严禁在页面加载/切换时默认聚焦输入框（禁止 `autofocus`）。
