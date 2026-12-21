#!/usr/bin/env bash
# USStock v1.0 VPS 幂等部署与回滚脚本（systemd + .venv + Caddy + timers，与 fuppan :8443 共存）
# 用法:
#   VPS_HOST=vps-main bash deploy/deploy-vps.sh [--host <ALIAS_OR_IP>] [--sync-data] [--force-positions] [--dry-run]
#   VPS_HOST=vps-main bash deploy/deploy-vps.sh [--host <ALIAS_OR_IP>] --rollback [--dry-run]

set -euo pipefail

HOST="${USSTOCK_VPS_HOST:-${VPS_HOST:-}}"
DRY_RUN=0
ROLLBACK=0
SYNC_DATA=0
FORCE_POSITIONS=0

while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="${2:?missing host}"; shift 2 ;;
    --sync-data) SYNC_DATA=1; shift ;;
    --force-positions) FORCE_POSITIONS=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --rollback) ROLLBACK=1; shift ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

[ -n "$HOST" ] || { echo "[ERROR] 请通过 --host <ALIAS_OR_IP> 或环境变量 USSTOCK_VPS_HOST / VPS_HOST 指定目标主机" >&2; exit 2; }

if [[ "$HOST" == *@* ]]; then
  SSH_TARGET="$HOST"
  SSH_ALIAS="${HOST#*@}"
elif [[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  SSH_TARGET="root@${HOST}"
  SSH_ALIAS="$HOST"
else
  SSH_TARGET="$HOST"
  SSH_ALIAS="$HOST"
fi
PUBLIC_HOST="$(ssh -G "$SSH_ALIAS" 2>/dev/null | awk '/^hostname / {print $2; exit}' || true)"
[ -n "$PUBLIC_HOST" ] || PUBLIC_HOST="$SSH_ALIAS"

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

run_cmd() {
  if [ "$DRY_RUN" -eq 1 ]; then echo "[dry-run] $*"; else "$@"; fi
}

if [ "$ROLLBACK" -eq 1 ]; then
  echo "[usstock-deploy] 执行 VPS 回滚 (${HOST})..."
  run_cmd ssh "${SSH_TARGET}" 'set -euo pipefail
    LATEST=$(ls -1dt /opt/usstock/.rollback/* 2>/dev/null | head -n 1 || true)
    [ -n "$LATEST" ] || { echo "[ERROR] 未找到可回滚快照" >&2; exit 1; }
    rm -rf /opt/usstock/scripts /opt/usstock/src /opt/usstock/schemas /opt/usstock/.agents
    cp -a "$LATEST/scripts" /opt/usstock/scripts
    [ -d "$LATEST/src" ] && cp -a "$LATEST/src" /opt/usstock/src
    [ -d "$LATEST/schemas" ] && cp -a "$LATEST/schemas" /opt/usstock/schemas
    [ -d "$LATEST/.agents" ] && cp -a "$LATEST/.agents" /opt/usstock/.agents
    [ -f "$LATEST/pyproject.toml" ] && cp -a "$LATEST/pyproject.toml" /opt/usstock/pyproject.toml
    systemctl restart usstock-portal
    for _ in $(seq 1 15); do
      if curl -sf http://127.0.0.1:8766/healthz >/dev/null; then
        echo "[OK] 已回滚至快照: $LATEST"
        exit 0
      fi
      sleep 1
    done
    echo "[ERROR] 回滚后 /healthz 探活超时" >&2
    exit 1
  '
  exit 0
fi

echo "[usstock-deploy] 1/4 创建远端回滚快照 (${HOST})..."
run_cmd ssh "${SSH_TARGET}" 'set -euo pipefail
  mkdir -p /opt/usstock/.rollback /opt/usstock/data
  if [ -d /opt/usstock/scripts ]; then
    TS=$(date +%Y%m%d-%H%M%S)
    SNAP="/opt/usstock/.rollback/${TS}"
    mkdir -p "$SNAP"
    cp -a /opt/usstock/scripts "$SNAP/scripts"
    [ -d /opt/usstock/src ] && cp -a /opt/usstock/src "$SNAP/src"
    [ -d /opt/usstock/schemas ] && cp -a /opt/usstock/schemas "$SNAP/schemas"
    [ -d /opt/usstock/.agents ] && cp -a /opt/usstock/.agents "$SNAP/.agents"
    [ -f /opt/usstock/pyproject.toml ] && cp -a /opt/usstock/pyproject.toml "$SNAP/pyproject.toml"
    ls -1dt /opt/usstock/.rollback/* 2>/dev/null | tail -n +4 | xargs -r rm -rf
  fi
'

echo "[usstock-deploy] 2/4 同步代码至 ${HOST}:/opt/usstock/..."
RSYNC_ARGS=(
  -az --delete
  --exclude=.git/
  --exclude=__pycache__/
  --exclude=*.pyc
  --exclude=*.egg-info/
  --exclude=.ruff_cache/
  --exclude=.pytest_cache/
  --exclude=.DS_Store
  --exclude=.venv/
  --exclude=.env
  --exclude=.rollback/
  --exclude=data/cache/
  --exclude=data/secrets.json
  --exclude=data/usstock.db*
  --exclude=data/.job_runner.lock
  --exclude=data/*.lock
  --exclude=data/**/*.lock
  --exclude=data/journal/trades.json
  --exclude=data/battle/
  --exclude=data/daily/
  --exclude=data/premarket/
  --exclude=data/weekly/
  --exclude=data/backtest/
  --exclude=data/watchlist.json
  --exclude=data/active_top100.json
  --exclude=reports/
)
if [ "$SYNC_DATA" -eq 0 ]; then
  RSYNC_ARGS+=(--exclude=data/)
elif [ "$FORCE_POSITIONS" -eq 0 ]; then
  RSYNC_ARGS+=(--exclude=data/positions.json)
fi

run_cmd rsync "${RSYNC_ARGS[@]}" "${REPO_ROOT}/" "${SSH_TARGET}:/opt/usstock/"

echo "[usstock-deploy] 3/4 更新远端 .venv、systemd 服务/定时器与 Caddy (:8444)..."
run_cmd ssh "${SSH_TARGET}" "HOST='${PUBLIC_HOST}';" 'set -euo pipefail
  cd /opt/usstock
  [ -x .venv/bin/python3 ] || python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip setuptools wheel
  .venv/bin/pip install -q --no-build-isolation -e .

  if [ ! -f /opt/usstock/.env ]; then
    TOKEN=""
    [ -f /opt/fuppan/.env ] && TOKEN=$(grep -E "^FUPPAN_PORTAL_TOKEN=" /opt/fuppan/.env | head -n 1 | cut -d= -f2- || true)
    [ -n "$TOKEN" ] || TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))")
    printf "USSTOCK_PORTAL_TOKEN=%s\nUSSTOCK_PORTAL_URL=https://%s:8444\n" "$TOKEN" "$HOST" > /opt/usstock/.env
    chmod 600 /opt/usstock/.env
  fi

  cp /opt/usstock/deploy/usstock-portal.service /etc/systemd/system/usstock-portal.service
  cp /opt/usstock/deploy/systemd/usstock-job@.service /etc/systemd/system/
  cp /opt/usstock/deploy/systemd/usstock-job-*.timer /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable usstock-portal >/dev/null 2>&1 || true
  for t in /opt/usstock/deploy/systemd/usstock-job-*.timer; do
    systemctl enable --now "$(basename "$t")" >/dev/null 2>&1 || true
  done

  mkdir -p /etc/caddy/conf.d
  cp /opt/usstock/deploy/Caddyfile.usstock /etc/caddy/conf.d/usstock.caddy
  if [ ! -f /etc/caddy/Caddyfile ] || ! grep -qE "^[[:space:]]*import[[:space:]]+/etc/caddy/conf\.d/\*\.caddy" /etc/caddy/Caddyfile; then
    if [ -f /etc/caddy/Caddyfile ]; then
      cp -a /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak.$(date +%Y%m%d-%H%M%S)"
    fi
    printf "# Managed multi-site entrypoint: keep site fragments isolated in /etc/caddy/conf.d/*.caddy\nimport /etc/caddy/conf.d/*.caddy\n" > /etc/caddy/Caddyfile
  fi
  if [ -f /etc/caddy/env ]; then
    set -a
    # shellcheck disable=SC1091
    . /etc/caddy/env
    set +a
  fi
  caddy validate --config /etc/caddy/Caddyfile >/dev/null
  systemctl reload caddy

  if command -v ufw >/dev/null 2>&1 && ! ufw status | grep -q "8444/tcp"; then
    ufw allow 8444/tcp comment "usstock Caddy HTTPS" >/dev/null
  fi

  systemctl restart usstock-portal
'

echo "[usstock-deploy] 4/4 /healthz 与 systemd timers 探活验证..."
run_cmd ssh "${SSH_TARGET}" "HOST='${PUBLIC_HOST}';" 'set -euo pipefail
  for _ in $(seq 1 20); do
    if curl -sf http://127.0.0.1:8766/healthz; then
      echo ""
      systemctl list-timers "usstock-*" --no-pager
      echo "[OK] usstock-portal v1.0 部署成功 -> https://${HOST}:8444"
      exit 0
    fi
    sleep 1
  done
  echo "[ERROR] /healthz 探活超时 (20s)" >&2
  journalctl -u usstock-portal -n 40 --no-pager >&2 || true
  exit 1
'
