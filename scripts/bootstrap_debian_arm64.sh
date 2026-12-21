#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${EDGE_REPO_URL:-https://github.com/jqime/edge-sec-agent.git}"
CHANNEL="${EDGE_UPDATE_CHANNEL:-stable}"
INSTALL_ROOT="${EDGE_INSTALL_ROOT:-/opt/edge-sec-agent}"
SERVICE_USER="${EDGE_SERVICE_USER:-edgesec}"
DRY_RUN="${EDGE_BOOTSTRAP_DRY_RUN:-0}"
FIREWALL=1

die() { echo "Bootstrap: $*" >&2; exit 1; }
usage() {
  echo "Uso: $0 [--repo-url URL] [--channel rama|tag] [--install-root RUTA] [--dry-run] [--without-firewall]"
}
while (($#)); do
  case "$1" in
    --repo-url|--channel|--install-root)
      [[ $# -ge 2 && -n "$2" && "$2" != -* ]] || die "falta un valor para $1"
      case "$1" in
        --repo-url) REPO_URL="$2" ;;
        --channel) CHANNEL="$2" ;;
        --install-root) INSTALL_ROOT="$2" ;;
      esac
      shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --without-firewall) FIREWALL=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "argumento no reconocido: $1" ;;
  esac
done

# The preview shares every host check with apply and never creates the target.
[[ "$DRY_RUN" == 0 || "$DRY_RUN" == 1 ]] || die "modo dry-run inválido"
[[ "$INSTALL_ROOT" =~ ^/[a-zA-Z0-9_./-]+$ && "$(realpath -m -- "$INSTALL_ROOT")" == "$INSTALL_ROOT" ]] ||
  die "use una ruta de instalación absoluta y canónica"
[[ "$SERVICE_USER" =~ ^[a-z_][a-z0-9_-]*$ && "$SERVICE_USER" != root ]] || die "usuario de servicio inválido"
case "$(uname -m)" in aarch64|arm64) ;; *) die "se requiere ARM64" ;; esac
[[ -r /etc/os-release ]] || die "no se puede identificar el sistema"
. /etc/os-release
[[ "${ID:-}" == debian || " ${ID_LIKE:-} " == *" debian "* ]] || die "se requiere Debian/DietPi"
[[ -d /run/systemd/system ]] || die "se requiere systemd iniciado"
(( DRY_RUN || EUID == 0 )) || die "la instalación requiere root"
if (( FIREWALL )) && [[ ! -d /sys/class/net/tailscale0 ]]; then
  die "falta la interfaz tailscale0. Configure y verifique su acceso antes de aplicar el firewall, o elija --without-firewall."
fi
mem_kib=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
(( mem_kib >= 450000 )) || die "se requieren al menos 450000 KiB de RAM"
parent="$INSTALL_ROOT"
while [[ ! -e "$parent" ]]; do parent=$(dirname -- "$parent"); done
[[ -d "$parent" ]] || die "la ruta de instalación atraviesa un archivo"
free_kib=$(df -Pk -- "$parent" | awk 'NR==2 {print $4}')
(( free_kib >= 2097152 )) || die "se requieren 2 GiB de espacio libre"

command -v git >/dev/null || die "instale git y ca-certificates para consultar el canal"
git check-ref-format "refs/heads/$CHANNEL" >/dev/null || die "canal inválido"
# Accept both annotated and lightweight tags. Prefer a branch of the same name.
refs=$(GIT_TERMINAL_PROMPT=0 git ls-remote --exit-code -- "$REPO_URL" \
  "refs/heads/$CHANNEL" "refs/tags/$CHANNEL" "refs/tags/$CHANNEL^{}") ||
  die "repositorio inaccesible o canal inexistente"
expected=$(awk -v c="$CHANNEL" '$2=="refs/heads/"c {branch=$1}
  $2=="refs/tags/"c {tag=$1} $2=="refs/tags/"c"^{}" {peeled=$1}
  END {print branch ? branch : (peeled ? peeled : tag)}' <<<"$refs")
[[ -n "$expected" ]] || die "no se pudo resolver el canal"

APP_DIR="$INSTALL_ROOT/app/current"
VENV_DIR="$INSTALL_ROOT/app/venv"
legacy=0
if [[ -d "$INSTALL_ROOT/.git" ]]; then
  [[ ! -e "$APP_DIR" || "$APP_DIR" -ef "$INSTALL_ROOT" ]] || die "dos checkouts en el mismo destino"
  legacy=1
  APP_DIR="$INSTALL_ROOT"
  VENV_DIR="$INSTALL_ROOT/venv"
fi
existing=0
if [[ -d "$APP_DIR/.git" ]]; then
  existing=1
  git_app=(git --no-optional-locks -c "safe.directory=$APP_DIR" -C "$APP_DIR")
  current=$("${git_app[@]}" rev-parse HEAD)
  [[ "$current" == "$expected" ]] || die "revisión instalada distinta; use scripts/update_safe.sh para actualizar"
  [[ -z "$("${git_app[@]}" status --porcelain)" ]] || die "el checkout instalado tiene cambios locales"
elif [[ -e "$APP_DIR" ]]; then
  die "destino de checkout existente sin repositorio"
fi
if id "$SERVICE_USER" >/dev/null 2>&1; then
  [[ "$(id -u "$SERVICE_USER")" != 0 && "$(id -gn "$SERVICE_USER")" == "$SERVICE_USER" ]] ||
    die "se requiere una cuenta de servicio sin privilegios con grupo propio"
fi
if (( DRY_RUN )); then
  printf 'Simulación correcta: ARM64, %s, %s KiB libres, canal %s en %s. Firewall solicitado: %s.\n' \
    "$ID" "$free_kib" "$CHANNEL" "$expected" "$FIREWALL"
  exit 0
fi

export DEBIAN_FRONTEND=noninteractive
packages=(git ca-certificates python3 python3-venv python3-pip curl sqlite3)
if (( FIREWALL )); then packages+=(iproute2 iptables); fi
missing=()
for package in "${packages[@]}"; do
  if [[ "$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null || true)" != installed ]]; then
    missing+=("$package")
  fi
done
if (( ${#missing[@]} )); then
  apt-get update -q
  apt-get install -y --no-install-recommends "${missing[@]}"
fi
if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --user-group --create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi
mkdir -p "$INSTALL_ROOT/app" "$INSTALL_ROOT/config"
[[ ! -L "$INSTALL_ROOT/backups" ]] || die "backup symlink"
install -d -m 0700 -o root -g root "$INSTALL_ROOT/backups"
for name in data reports logs; do
  dir="$INSTALL_ROOT/$name"
  if [[ ! -d "$dir" ]]; then install -d -m 0750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$dir"; fi
  runuser -u "$SERVICE_USER" -- test -w "$dir" || die "directorio inaccesible para $SERVICE_USER: $dir"
done
if (( ! existing )); then
  git clone --branch "$CHANNEL" -- "$REPO_URL" "$APP_DIR"
  [[ "$(git -C "$APP_DIR" rev-parse HEAD)" == "$expected" ]] || die "el canal cambió durante la instalación"
fi
if (( legacy )); then
  [[ -e "$INSTALL_ROOT/app/current" ]] || ln -s "$APP_DIR" "$INSTALL_ROOT/app/current"
  [[ -L "$INSTALL_ROOT/app/venv" || -e "$INSTALL_ROOT/app/venv" ]] || ln -s "$VENV_DIR" "$INSTALL_ROOT/app/venv"
fi
if [[ ! -x "$VENV_DIR/bin/python" ]]; then python3 -m venv "$VENV_DIR"; fi
"$VENV_DIR/bin/python" -m pip --disable-pip-version-check install -q \
  -r "$APP_DIR/requirements.txt" -r "$APP_DIR/requirements-dev.txt"

"$VENV_DIR/bin/python" -m pip check
ENV_FILE="$INSTALL_ROOT/config/edge-sec-agent.env"
if [[ ! -e "$ENV_FILE" ]]; then
  (umask 027; cat > "$ENV_FILE" <<ENV
EDGE_DB_PATH=$INSTALL_ROOT/data/history.db
REPORTS_DIR=$INSTALL_ROOT/reports
EDGE_REPORTS_DIR=$INSTALL_ROOT/reports
EDGE_SECRETS_PATH=$INSTALL_ROOT/secrets.env
EDGE_MODEL=tinyllama:1.1b
EDGE_UPDATE_CHANNEL=$CHANNEL
EDGE_INSTALL_ROOT=$INSTALL_ROOT
ENV
  )
  chown "root:$SERVICE_USER" "$ENV_FILE"
fi

units=(edge-sec-agent.service edge-sec-agent-{health,backup,sample,update}.{service,timer})
if (( FIREWALL )); then units+=(edge-firewall.service); fi
staged=$(mktemp -d)
trap 'rm -rf -- "$staged"' EXIT
for unit in "${units[@]}"; do
  sed -e "s|/opt/edge-sec-agent|$INSTALL_ROOT|g" \
    -e "s/^User=edgesec$/User=$SERVICE_USER/" -e "s/^Group=edgesec$/Group=$SERVICE_USER/" \
    "$APP_DIR/systemd/$unit" > "$staged/$unit"
  dest="/etc/systemd/system/$unit"
  if [[ -e "$dest" ]] && ! cmp -s "$staged/$unit" "$dest"; then
    die "unidad local diferente: $dest. Revise las diferencias antes de instalar."
  fi
done
systemd-analyze verify "$staged"/*
for unit in "${units[@]}"; do
  dest="/etc/systemd/system/$unit"
  if [[ ! -e "$dest" ]]; then install -m 0644 "$staged/$unit" "$dest"; fi
done
systemctl daemon-reload
if (( FIREWALL )); then systemctl enable --now edge-firewall.service; fi
systemctl enable --now edge-sec-agent.service edge-sec-agent-health.timer edge-sec-agent-backup.timer edge-sec-agent-sample.timer
curl --fail --silent --show-error --retry 8 --retry-connrefused --retry-delay 1 --max-time 10 \
  http://127.0.0.1:5000/readyz >/dev/null || die "SQLite no está preparado; revise edge-sec-agent.service"
metadata="$INSTALL_ROOT/data/last_update.json"
if [[ ! -e "$metadata" ]]; then
  tmp=$(mktemp "$INSTALL_ROOT/data/.bootstrap.XXXXXXXX")
  python3 - "$CHANNEL" "$expected" > "$tmp" <<'PY'
import json, sys
from datetime import datetime, timezone
print(json.dumps(dict(channel=sys.argv[1], commit=sys.argv[2], updated_at=datetime.now(timezone.utc).isoformat())))
PY
  chmod 0644 "$tmp"
  mv -T -- "$tmp" "$metadata"
fi
echo "Agente instalado en $INSTALL_ROOT ($expected). Copias, muestreo y salud activos. Actualización automática opt-in."
