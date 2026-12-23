#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# -lt 1 ]]; then
  echo "Uso: $0 /ruta/backup-dir" >&2
  exit 2
fi

BACKUP_DIR="$1"
INSTALL_ROOT="${EDGE_INSTALL_ROOT:-/opt/edge-sec-agent}"
DATA_DIR="${EDGE_DATA_DIR:-$INSTALL_ROOT/data}"
if [[ -z "${EDGE_DATA_DIR:-}" && -z "${EDGE_INSTALL_ROOT:-}" && -n "${EDGE_DB_PATH:-}" ]]; then
  DATA_DIR="$(dirname "$EDGE_DB_PATH")"
fi
REPORTS_DIR="${EDGE_REPORTS_DIR:-$INSTALL_ROOT/reports}"

exec python3 "$(dirname "$0")/restore_state.py" "$BACKUP_DIR" "$DATA_DIR" "$REPORTS_DIR"
