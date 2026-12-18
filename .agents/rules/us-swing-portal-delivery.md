# Web Portal 交付规范（已废弃离线 HTML 看板）

本仓库采用 **JSON SSOT + FastAPI Web Portal** 架构，**严禁**生成任何离线 `.html` 报告或 HTML Artifact 预览稿：

1. 完成美股每日复盘（`data/daily/YYYY-MM-DD.json`）后，运行收口校验与回测闭环：
   ```bash
   .venv/bin/python scripts/daily_review.py data/daily/YYYY-MM-DD.json --finalize
   ```
2. 如需同步至 VPS 线上看板，运行：
   ```bash
   bash deploy/deploy-vps.sh --host 23.94.70.80 --sync-data
   ```
3. 在对话回复中直接给出简洁摘要与 Web Portal 链接（`https://23.94.70.80:8444/daily?date=YYYY-MM-DD`）。
