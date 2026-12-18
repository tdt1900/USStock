#!/usr/bin/env bash
# 从 VPS 拉回最新 data/（避免覆盖线上网页修改的 positions.json 等数据）
set -euo pipefail

HOST="${USSTOCK_VPS_HOST:-}"
[ -n "$HOST" ] || { echo "[ERROR] 请设置环境变量 USSTOCK_VPS_HOST 或传入 --host" >&2; exit 2; }
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

rsync -az \
  --exclude=cache/ \
  --exclude=secrets.json \
  --exclude=usstock.db* \
  --exclude=*.lock \
  "root@${HOST}:/opt/usstock/data/" \
  "${REPO_ROOT}/data/"

echo "[OK] 已从 ${HOST}:/opt/usstock/data/ 同步到本地 data/"
