#!/usr/bin/env bash
set -euo pipefail

# Keep the original positional release/channel spelling as an alias.
if [[ $# -gt 0 && "$1" != -* ]]; then
  channel=$1
  shift
  set -- --channel "$channel" "$@"
fi
if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
  bootstrap="$(dirname -- "${BASH_SOURCE[0]}")/scripts/bootstrap_debian_arm64.sh"
  if [[ -f "$bootstrap" ]]; then exec bash "$bootstrap" "$@"; fi
fi

# Standalone download. Use a reviewed checkout for a write-free preview.
channel="${EDGE_UPDATE_CHANNEL:-stable}"
repo="${EDGE_REPO_URL:-https://github.com/jqime/edge-sec-agent.git}"
args=("$@")
while (($#)); do
  case "$1" in
    --dry-run) echo "Para simular sin escrituras, ejecute ./install.sh --dry-run desde un clon." >&2; exit 2 ;;
    -h|--help) echo "Uso: install.sh [canal|--channel canal] [--repo-url URL] [--install-root ruta] [--without-firewall]"; exit 0 ;;
    --channel|--repo-url|--install-root)
      [[ $# -ge 2 && -n "$2" && "$2" != -* ]] || { echo "Falta el valor de $1" >&2; exit 2; }
      case "$1" in --channel) channel=$2 ;; --repo-url) repo=$2 ;; esac
      shift 2 ;;
    --without-firewall) shift ;;
    *) echo "Argumento no reconocido: $1" >&2; exit 2 ;;
  esac
done
if [[ "${EDGE_BOOTSTRAP_DRY_RUN:-0}" == 1 ]]; then
  echo "La simulación requiere un clon local." >&2; exit 2
fi
command -v git >/dev/null || { echo "Instale git y ca-certificates antes de descargar el canal." >&2; exit 1; }
tmp_dir=$(mktemp -d)
trap 'rm -rf -- "$tmp_dir"' EXIT
GIT_TERMINAL_PROMPT=0 git clone --quiet --depth 1 --branch "$channel" -- "$repo" "$tmp_dir/source"
bash "$tmp_dir/source/scripts/bootstrap_debian_arm64.sh" "${args[@]}"
