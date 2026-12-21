#!/usr/bin/env bash
set -euo pipefail

INSTALL_ROOT="${EDGE_INSTALL_ROOT:-/opt/edge-sec-agent}"
APP_DIR="${EDGE_APP_DIR:-$INSTALL_ROOT/app/current}"
LOCK_FILE="${EDGE_UPDATE_LOCK_FILE:-$INSTALL_ROOT/update.lock}"
SERVICE_NAME="${EDGE_SERVICE_NAME:-edge-sec-agent}"
CHANNEL="${EDGE_UPDATE_CHANNEL:-stable}"
HEALTH_URL="${EDGE_HEALTH_URL:-http://127.0.0.1:5000/readyz}"
TIMEOUT_SEC="${EDGE_UPDATE_TIMEOUT_SEC:-900}"
DRY_RUN=0
git_safe() {
  git -C "$APP_DIR" "$@"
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

[[ "$CHANNEL" != -* && "$CHANNEL" != *"@{"* ]] || exit 2
git check-ref-format "refs/heads/$CHANNEL"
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

if [[ "$(realpath "$0")" == "$APP_DIR/scripts/update_safe.sh" ]]; then
  /usr/bin/python3 -I /usr/local/libexec/edge-verify.py "$INSTALL_ROOT"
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
if git_safe ls-tree -r "$NEW_SHA" | grep '^120000 ' >/dev/null; then
  echo "El candidato contiene enlaces simbólicos" >&2
  exit 1
fi
TARGET_SHA="$(git_safe rev-parse --verify "refs/heads/$CHANNEL" 2>/dev/null || true)"
if [[ -n "$TARGET_SHA" ]] && ! git_safe merge-base --is-ancestor "$TARGET_SHA" "$NEW_SHA"; then
  echo "El canal local $CHANNEL diverge de origin/$CHANNEL. Abortando actualización." >&2
  exit 1
fi

VENV_DIR="$INSTALL_ROOT/app/venv"
[[ -x "$VENV_DIR/bin/python" ]] || { echo "Missing Python environment" >&2; exit 1; }
[[ -z "${EDGE_EXPECTED_SHA:-}" || "$NEW_SHA" == "$EDGE_EXPECTED_SHA" ]] || exit 1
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

candidate="$VENV_DIR"
previous=""
if ! git_safe diff --quiet "$OLD_SHA" "$NEW_SHA" -- requirements.txt requirements-dev.txt; then
  candidate=$(mktemp -d "$INSTALL_ROOT/app/env.XXXXXXXX")
  chmod 0755 "$candidate"
  previous="$candidate.previous"
fi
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

  if [[ -n "$previous" && ( -e "$previous" || -L "$previous" ) ]]; then
    if [[ -L "$VENV_DIR" && "$(readlink "$VENV_DIR")" == "$candidate" ]]; then
      unlink "$VENV_DIR"
    fi
    mv -T "$previous" "$VENV_DIR"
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

(
  export PATH="$candidate/bin:$PATH"
  validation=$(mktemp -d)
  trap 'rm -rf -- "$validation"' EXIT
  git_safe archive "$NEW_SHA" | tar -x -C "$validation"
  cd -- "$validation"
  unset EDGE_INSTALL_ROOT EDGE_DATA_DIR EDGE_REPORTS_DIR EDGE_BACKUPS_DIR EDGE_APP_DIR
  unset EDGE_UPDATE_LOCK_FILE EDGE_SERVICE_NAME EDGE_PARENT_SHARED_FD PYTHONPATH
  unset EDGE_HEALTH_URL EDGE_EXPECTED_SHA EDGE_UPDATE_CHANNEL EDGE_ALLOW_MAIN_UPDATE
  export EDGE_DB_PATH="$validation/history.db" REPORTS_DIR="$validation/reports"
  export SECRETS_PATH="$validation/secrets.env" EDGE_SECRETS_PATH="$validation/secrets.env"
  if [[ "$candidate" != "$VENV_DIR" ]]; then
    python3 -m venv "$candidate"
    timeout "$TIMEOUT_SEC" "$candidate/bin/python" -m pip install --only-binary=:all: -r requirements.txt -r requirements-dev.txt
  fi
  "$candidate/bin/python" -m pip check
  "$candidate/bin/python" -m pip install --no-index --dry-run -r requirements.txt -r requirements-dev.txt
  timeout "$TIMEOUT_SEC" "$candidate/bin/python" -m compileall -q src
  timeout "$TIMEOUT_SEC" "$candidate/bin/ruff" check src tests
  timeout "$TIMEOUT_SEC" "$candidate/bin/mypy" src --ignore-missing-imports
  timeout "$TIMEOUT_SEC" "$candidate/bin/pytest" tests -q
)
git_safe checkout --detach "$NEW_SHA"
if [[ "$candidate" != "$VENV_DIR" ]]; then
  mv -T "$VENV_DIR" "$previous"
  ln -s "$candidate" "$VENV_DIR"
fi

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
