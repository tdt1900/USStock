# Antigravity HTML 看板直接预览规范

在 Antigravity 中完成美股每日复盘（`data/daily/YYYY-MM-DD.json` 校验通过）后，除归档至 `reports/YYYY-MM-DD-us-swing-review.html` 与 `reports/index.html` 外，**必须同步注册为可直接在 Antigravity 侧栏预览的独立 HTML Artifact**：

1. 先运行渲染脚本生成内嵌历史日期切换器的自包含 HTML 预览稿：
   ```bash
   .venv/bin/python .agents/skills/us-swing-review/scripts/render_html.py data/daily/YYYY-MM-DD.json --artifact-out data/cache/preview_YYYY-MM-DD.html
   ```
2. 读取 `data/cache/preview_YYYY-MM-DD.html` 内容，使用原生 `write_file` 工具将其写入当前会话的 `<Artifact Directory Path>/us-swing-review-YYYY-MM-DD.html`，并必须附带：
   ```json
   "ArtifactMetadata": {
     "UserFacing": true,
     "RequestFeedback": false,
     "Summary": "美股 Top 100 波段复盘暗黑 HTML 看板（YYYY-MM-DD），支持股票代码点击联动高亮与历史日期切换。"
   }
   ```
3. 因复盘看板为多表全屏仪表盘（高度 > 450px），采用 **Standalone Side-Pane Artifact** 方式呈现（不强行塞进聊天流内联滚动框），在回复中给出 Artifact 链接供一键在 Antigravity 内直接预览。
