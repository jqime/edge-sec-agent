#!/usr/bin/env bash
set -euo pipefail

INSTALL_ROOT="${EDGE_INSTALL_ROOT:-/opt/edge-sec-agent}"
APP_DIR="${EDGE_APP_DIR:-$INSTALL_ROOT/app/current}"
LOCK_FILE="${EDGE_UPDATE_LOCK_FILE:-$INSTALL_ROOT/update.lock}"
SERVICE_NAME="${EDGE_SERVICE_NAME:-edge-sec-agent}"
CHANNEL="${EDGE_UPDATE_CHANNEL:-stable}"
HEALTH_URL="${EDGE_HEALTH_URL:-http://127.0.0.1:5000/v1/global/health}"
TIMEOUT_SEC="${EDGE_UPDATE_TIMEOUT_SEC:-900}"
DRY_RUN=0
git_safe() {
  git -c "safe.directory=$APP_DIR" -C "$APP_DIR" "$@"
}

usage() {
  echo "Uso: $0 [--dry-run] [--channel stable]"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --channel) CHANNEL="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Argumento no soportado: $1" >&2; usage; exit 2 ;;
  esac
done

if [[ "$CHANNEL" == "main" || "$CHANNEL" == "master" ]]; then
  if [[ "${EDGE_ALLOW_MAIN_UPDATE:-0}" != "1" ]]; then
    echo "Actualización de $CHANNEL bloqueada por seguridad. Usa EDGE_ALLOW_MAIN_UPDATE=1 explícitamente." >&2
    exit 1
  fi
fi

if [[ ! -d "$APP_DIR/.git" ]]; then
  echo "No hay repo Git en $APP_DIR" >&2
  exit 1
fi

source "$(dirname "${BASH_SOURCE[0]}")/maintenance.sh"
maintenance_data="${EDGE_DATA_DIR:-$INSTALL_ROOT/data}"
if [[ -z "${EDGE_DATA_DIR:-}" && -z "${EDGE_INSTALL_ROOT:-}" && -n "${EDGE_DB_PATH:-}" ]]; then
  maintenance_data="$(dirname "$EDGE_DB_PATH")"
fi
if (( DRY_RUN )); then
  # A preview reads Git only. Observe existing locks without creating their files.
  if [[ -e "$maintenance_data/.edge-maintenance.lock" || -L "$maintenance_data/.edge-maintenance.lock" ]]; then
    edge_maintenance_lock "$maintenance_data" || exit 75
  elif [[ -e "$maintenance_data/.edge-restore" || -L "$maintenance_data/.edge-restore" ]]; then
    echo "Mantenimiento: recuperación pendiente." >&2; exit 75
  fi
  if [[ -e "$LOCK_FILE" ]]; then
    exec 9<"$LOCK_FILE"
    flock -n 9 || { echo "Ya hay una actualización en curso." >&2; exit 1; }
  fi
else
  edge_maintenance_lock "$maintenance_data" || exit 75
  exec 9>>"$LOCK_FILE"
  flock -n 9 || { echo "Ya hay una actualización en curso." >&2; exit 1; }
fi

changes=$(git_safe --no-optional-locks status --porcelain)
if [[ -n "$changes" ]]; then
  echo "Repositorio con cambios locales. Abortando actualización segura." >&2
  exit 1
fi

OLD_SHA="$(git_safe rev-parse HEAD)"
OLD_BRANCH="$(git_safe symbolic-ref --quiet --short HEAD || true)"
REMOTE_REF="refs/remotes/origin/$CHANNEL"

if [[ "$DRY_RUN" -eq 1 ]]; then
  git_safe ls-remote --exit-code origin "refs/heads/$CHANNEL" >/dev/null
  echo "[DRY-RUN] Respaldo, validación y actualización de $OLD_SHA desde origin/$CHANNEL"
  exit 0
fi

git_safe fetch --prune origin
NEW_SHA="$(git_safe rev-parse --verify "$REMOTE_REF^{commit}")"
TARGET_SHA="$(git_safe rev-parse --verify "refs/heads/$CHANNEL" 2>/dev/null || true)"
if [[ -n "$TARGET_SHA" ]] && ! git_safe merge-base --is-ancestor "$TARGET_SHA" "$NEW_SHA"; then
  echo "El canal local $CHANNEL diverge de origin/$CHANNEL. Abortando actualización." >&2
  exit 1
fi

VENV_DIR="$INSTALL_ROOT/app/venv"
for tool in ruff mypy pytest; do
  if [[ ! -x "$VENV_DIR/bin/$tool" ]]; then
    echo "Entorno de validación incompleto: falta $VENV_DIR/bin/$tool" >&2
    exit 1
  fi
done

EDGE_PARENT_SHARED_FD="$edge_lock_fd" "$APP_DIR/scripts/backup_state.sh"

wait_for_health() {
  local attempt
  for attempt in 1 2 3 4 5; do
    if curl --fail --silent --max-time 5 "$HEALTH_URL" >/dev/null; then
      return 0
    fi
    sleep 1
  done
  return 1
}

restart_attempted=0
branch_updated=0
metadata_tmp=""
rollback() {
  local status=$?
  trap - EXIT INT TERM
  if [[ -n "$metadata_tmp" ]]; then
    rm -f -- "$metadata_tmp" || true
  fi
  if [[ "$status" -eq 0 ]]; then
    return
  fi

  echo "Actualización fallida. Restaurando $OLD_SHA..." >&2
  if ! git_safe checkout --detach "$OLD_SHA"; then
    echo "No se pudo restaurar el checkout a $OLD_SHA" >&2
    exit 1
  fi
  if [[ "$branch_updated" -eq 1 ]]; then
    if [[ -n "$TARGET_SHA" ]]; then
      git_safe branch --force "$CHANNEL" "$TARGET_SHA"
    else
      git_safe branch --delete --force "$CHANNEL"
    fi
  fi
  if [[ -n "$OLD_BRANCH" ]]; then
    git_safe checkout "$OLD_BRANCH"
  fi
  if [[ "$restart_attempted" -eq 1 ]]; then
    if ! systemctl restart "$SERVICE_NAME" || ! wait_for_health; then
      echo "Checkout restaurado; el servicio sigue sin pasar el control de salud." >&2
      exit 1
    fi
  fi
  echo "Rollback completado: $OLD_SHA" >&2
  exit "$status"
}
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

git_safe checkout --detach "$NEW_SHA"
timeout "$TIMEOUT_SEC" python3 -m compileall "$APP_DIR/src"
timeout "$TIMEOUT_SEC" "$VENV_DIR/bin/ruff" check "$APP_DIR/src" "$APP_DIR/tests"
timeout "$TIMEOUT_SEC" "$VENV_DIR/bin/mypy" "$APP_DIR/src" --ignore-missing-imports
# Importing src.database initializes SQLite during pytest collection.
(
  cd -- "$APP_DIR"
  validation=$(mktemp -d)
  trap 'rm -rf -- "$validation"' EXIT
  unset EDGE_INSTALL_ROOT EDGE_DATA_DIR EDGE_REPORTS_DIR EDGE_BACKUPS_DIR EDGE_APP_DIR
  unset EDGE_UPDATE_LOCK_FILE EDGE_SERVICE_NAME EDGE_PARENT_SHARED_FD
  export EDGE_DB_PATH="$validation/history.db" REPORTS_DIR="$validation/reports"
  export SECRETS_PATH="$validation/secrets.env" EDGE_SECRETS_PATH="$validation/secrets.env"
  timeout "$TIMEOUT_SEC" "$VENV_DIR/bin/pytest" "$APP_DIR/tests" -q
)

restart_attempted=1
systemctl restart "$SERVICE_NAME"
if ! wait_for_health; then
  echo "Falló el control de salud tras la actualización." >&2
  exit 1
fi

mkdir -p "$INSTALL_ROOT/data"
metadata_tmp="$(mktemp "$INSTALL_ROOT/data/.last_update.XXXXXXXX")"
printf '{"updated_at":"%s","channel":"%s","commit":"%s","previous_commit":"%s"}\n' \
  "$(date -u +%FT%TZ)" "$CHANNEL" "$NEW_SHA" "$OLD_SHA" > "$metadata_tmp"
chmod 0644 "$metadata_tmp"
git_safe checkout -B "$CHANNEL" "$NEW_SHA"
branch_updated=1
mv -f -- "$metadata_tmp" "$INSTALL_ROOT/data/last_update.json"
trap - EXIT INT TERM
echo "Update seguro completado (canal=$CHANNEL, commit=$NEW_SHA)"
