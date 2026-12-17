#!/bin/bash
# cowrie_alert.sh — Lee el log JSON de Cowrie y envía alertas a Telegram (anti-spam por IP).
# Rutas derivadas del propio fichero; secretos fuera de Git (SECRETS_PATH o <repo>/secrets.env).
set -Eeuo pipefail
export LC_ALL=C

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd -P)"

COWRIE_LOG="${COWRIE_LOG:-/opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json}"
STATE_DIR="${COWRIE_ALERT_STATE_DIR:-$PROJECT_ROOT/data}"
SECRETS="${SECRETS_PATH:-$PROJECT_ROOT/secrets.env}"
SUPPRESS_SECONDS="${COWRIE_ALERT_SUPPRESS:-300}"

log() { printf '%s cowrie_alert: %s\n' "$(date -Is)" "$*" >&2; }

if [ -f "$SECRETS" ]; then
    set +eu
    . "$SECRETS" >/dev/null 2>&1 || true
    set -eu
fi
TOKEN="${TELEGRAM_BOT_TOKEN:-}"
CHAT_ID="${TELEGRAM_CHAT_ID:-}"

if [ -z "$TOKEN" ] || [ -z "$CHAT_ID" ]; then
    log "configure TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID para las alertas opcionales"
    exit 78
fi

export TELEGRAM_BOT_TOKEN="$TOKEN" TELEGRAM_CHAT_ID="$CHAT_ID"
export COWRIE_LOG COWRIE_ALERT_STATE_DIR="$STATE_DIR" COWRIE_ALERT_SUPPRESS="$SUPPRESS_SECONDS"
exec python3 -I -B "$SCRIPT_DIR/cowrie_alert.py" "$@"
