# USStock VPS 独立部署指南（:8444）

采用与 `fuppan` 一致的 **systemd + `.venv` + Caddy** 轻量方案（不使用 Docker），与同机 `fuppan`（`:8443` / `127.0.0.1:8765`）及 VLESS（`:443`）完全隔离共存：

- **安装目录**：`/opt/usstock`
- **内部端口**：`127.0.0.1:8766`（`usstock-portal.service`，`MemoryMax=250M`）
- **对外 HTTPS**：`https://<YOUR_VPS_HOST>:8444`（Caddy `tls internal`）
- **登录口令**：首次部署时自动读取 `/opt/fuppan/.env` 中的 `FUPPAN_PORTAL_TOKEN` 写入 `/opt/usstock/.env` 的 `USSTOCK_PORTAL_TOKEN`（如不存在则自动随机生成），使用同一口令即可访问。

## 常用运维命令

```bash
# 首次部署或同步最新复盘 JSON 数据上云
bash deploy/deploy-vps.sh --host <YOUR_VPS_HOST> --sync-data

# 仅发布代码更新（不覆盖线上 data/）
bash deploy/deploy-vps.sh --host <YOUR_VPS_HOST>

# 从 VPS 拉回最新 data/（如网页端修改了持仓）
USSTOCK_VPS_HOST=<YOUR_VPS_HOST> bash deploy/sync-from-vps.sh

# 异常一键回滚到上一份快照
bash deploy/deploy-vps.sh --host <YOUR_VPS_HOST> --rollback
```
