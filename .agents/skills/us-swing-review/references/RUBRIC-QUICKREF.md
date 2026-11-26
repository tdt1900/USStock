# 美股护城河波段复盘口径 · 速查红线卡（RUBRIC-QUICKREF v1.1）

> 所有枚举与数值红线均由 `scripts/validate_review.py` 在渲染 HTML 看板前强制门禁校验。

## 一、 核心枚举词表（严禁自造词）

| 字段 | 唯一允许词表 | 说明 |
| :--- | :--- | :--- |
| **大盘环境 (`regime.status`)** | `GREEN` / `YELLOW` / `RED` | 绿灯(60%~100%) / 黄灯(20%~50%) / 红灯(0%~15%仅留无风险老仓) |
| **持仓风险状态 (`riskState`)** | `RISK_FREE` / `AT_RISK` | `stopPrice >= entryPrice` 为无风险底仓（在险 $0） |
| **护城河梯队 (`moatTier`)** | `CORE_MOAT` / `EMERGING_MOAT` | 宽护城河核心龙头 / 高壁垒成长新贵 |
| **主线线级 (`tier`)** | `T1` (≤2条) / `T2` (≤2条) / `伴生` / `脉冲` | T1/T2 要求池内有效活跃股 `≥ 3` 只（防小样本失真） |
| **主线阶段 (`stage`)** | `启动` / `发酵` / `加速` / `高潮` / `分歧` / `退潮·初退` / `退潮·深退` / `退潮·退尽` | 跨日连续追踪 |
| **主线跨日状态 (`currStatus`)** | `延续` / `高位分化` / `退潮` | `prevStatus` 首日可填 `—` |
| **参与裁量 (`participation`)** | `跟踪` / `观察` / `降权` / `不宜新开` | 受大盘红灯、Open Heat 阀门、止损宽度与乖离度四重约束 |
| **退潮主因 (`reason`)** | `利好兑现` / `逻辑证伪` / `拥挤估值回调` / `宏观利率压制` / `业绩不及预期` / `资金高低切` | 明确资金流出原因与去向 |

## 二、 九大不可触犯红线（由 `validate_review.py` 数值化卡点）

1. **红灯与 Open Heat 双重封顶**：当 `regime.status == "RED"` **或** `portfolioSummary.openHeatPct >= maxOpenHeatPct (3.0%)` 时，任何新标的 `participation` **严禁**标为 `跟踪`（最高 `观察`）。
2. **高弹性硬门槛**：`focusList` 所有入选标的必须满足 **`adr20Pct >= 2.2`**，放弃低波慢牛。
3. **止损宽度数值强校验**：每只聚焦股必须 `0 < stopPrice < close`，且 `跟踪` 级标的 `((close - stopPrice) / close * 100) / adr20Pct <= 1.25`。
4. **高乖离防追高卡点**：`dist20emaAtr > 2.0` 的标的，`entryPlan` 必须明确含“回踩 / 不追高 / 低吸”字样，且 `tosOrder.orderMode` 严禁使用突破追高单（`BREAKOUT_STP_LMT`）。
5. **形态互斥纯净性**：同一标的 `setups` 不得同时出现 `WedgePop` 与 `EMACrossback`。
6. **主线与退潮互斥 & 小样本防噪**：同一题材不得同时出现在 `mainlines` 与 `fadingThemes`；活跃成分股 `< 3` 只的题材禁止评为 `T1/T2`。
7. **T1/T2 数量上限 & 必有证伪**：`T1 ≤ 2`，`T2 ≤ 2`，每条主线必填非空的 `keyValidation` 与 `falsification`。
8. **美股色彩语义**：HTML 看板严格遵循 **绿涨（`#22c55e`）/ 红跌（`#ef4444`）**。
9. **收盘定版纯净性**：`mode == "closing"` 时不得残留“暂定”字样，催化消息须经公开检索核实。
