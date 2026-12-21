#!/usr/bin/env bash
# 从 VPS 拉回最新 data/（避免覆盖线上网页修改的 positions.json 等数据）
set -euo pipefail

HOST="${USSTOCK_VPS_HOST:-${VPS_HOST:-}}"
while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="${2:?missing host}"; shift 2 ;;
    -h|--help) sed -n '2,2p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
[ -n "$HOST" ] || { echo "[ERROR] 请设置环境变量 USSTOCK_VPS_HOST / VPS_HOST 或传入 --host" >&2; exit 2; }
if [[ "$HOST" == *@* ]]; then
  SSH_TARGET="$HOST"
elif [[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  SSH_TARGET="root@${HOST}"
else
  SSH_TARGET="$HOST"
fi
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

rsync -az \
  --exclude=cache/ \
  --exclude=secrets.json \
  --exclude=usstock.db* \
  --exclude=*.lock \
  "${SSH_TARGET}:/opt/usstock/data/" \
  "${REPO_ROOT}/data/"

echo "[OK] 已从 ${SSH_TARGET}:/opt/usstock/data/ 同步到本地 data/"
