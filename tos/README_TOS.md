# thinkorswim (ToS) 实盘联动操作指南

本目录提供与 **USStock 护城河高弹性日度风控系统** 100% 同口径的 `thinkorswim` 图表脚本、一键粘贴订单（`Paste Order` / `1st Triggers OCO`）与持仓 CSV 同步说明。

---

## 一、 安装主图 HUD 与 RS 蓝点指标（仅需配置一次）

1. 打开 **thinkorswim 桌面端**，切换到 **Charts** 标签页。
2. 点击顶部烧杯图标 **Studies -> Edit Studies... -> Create...**。
3. 将名称改为 `USStock_Swing_HUD`，清空默认代码，完整复制粘贴 [USStock_Swing_HUD.ts](./USStock_Swing_HUD.ts) 的内容并点击 **OK -> Apply**。
4. **看图效果**：
   - 自动绘制 `10EMA / 20EMA / 21EMA / 50SMA / 200SMA`；
   - 左上角实时显示：`ADR20%`（`≥2.2%` 亮绿灯）、`20日均成交额`、`RVOL`、`距20EMA的ATR乖离倍数`（`>2.0x ATR` 自动变红防追高）、按 `0.85%` 风险计算的**建议股数**、**结构止损价**与 **`+2.0R` 减半推保本（解锁无风险）目标价**；
   - 当相对 `SPY` 创 60 日新高而股价尚未突破箱体时，K 线下方自动点亮天蓝色 **RS Blue Dot**。

---

## 二、 在 ToS 中一键粘贴复盘生成的订单指令

每日复盘 HTML 看板与 `stock_deep_dive.py` 会直接生成标准 ToS 剪贴板指令，例如：
```text
BUY +38 SPOT @622.10 STP 618.00 GTC
```

### 快速执行步骤：
1. 在复盘看板点击 **「📋 复制 ToS 主单」**。
2. 切到 thinkorswim 的 **Trade -> Active Trader** 或 **Chart -> 右键菜单**，点击底部 **Order Entry Tools** 右侧的剪贴板图标 **`Paste order from clipboard`**，订单参数（方向、股数、Stop-Limit 触发价与防滑点上限、`GTC`）会自动填好。
3. 将订单高级类型切换为 **`1st Triggers OCO`**，添加两条括号子单（参数已在看板直接算好）：
   - **止损保护腿**：`SELL -38 SPOT @594.00 STP GTC`
   - **解锁无风险锁利腿（`+2.0R` 减半）**：`SELL -19 SPOT @666.00 LMT GTC`
4. 一旦 `+2.0R` 减半成交，在 **Monitor -> Working Orders** 中把剩余 `19` 股的 `STP` 止损单价格拖到成本价 `$618.00`，即刻进入 **🟢 无风险持仓（Free Roll）**！

---

## 三、 同步持仓的两种方式（任选其一）

### 方式 A：极简手改 `data/positions.json`（平时最快，仅 4 个字段）
直接编辑（或在对话中让 Agent 更新）[positions.json](../data/positions.json)：
```json
{
  "accountEquity": 100000.0,
  "defaultRiskPct": 0.85,
  "maxOpenHeatPct": 3.0,
  "maxSinglePosPct": 30.0,
  "lockProfitR": 2.0,
  "positions": [
    {
      "symbol": "SPOT",
      "shares": 38,
      "entryPrice": 618.00,
      "stopPrice": 594.00,
      "entryDate": "2026-11-25"
    }
  ]
}
```
> 当你把某只票止损推上成本价（`stopPrice >= entryPrice`）后，系统会自动将其识别为 **🟢 无风险底仓**，释放 `Open Heat` 额度！

### 方式 B：从 ToS 导出 CSV 一键同步
1. 在 ToS 顶部点击 **Monitor -> Account Statement**，右上角菜单选择 **Export to File...** 保存 `.csv`。
2. 运行同步命令：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/sync_tos_csv.py ~/Downloads/2026-11-26-AccountStatement.csv
   ```
   脚本会自动提取账户净值、当前正股持仓成本以及你在 `Working Orders` 里挂着的 `STP` 止损单价格写入 `data/positions.json`（若某只持仓漏挂止损单会立即标黄警告）。
