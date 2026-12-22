#!/usr/bin/env bash
set -euo pipefail

INSTALL_ROOT="${EDGE_INSTALL_ROOT:-/opt/edge-sec-agent}"
DATA_DIR="${EDGE_DATA_DIR:-$INSTALL_ROOT/data}"
if [[ -z "${EDGE_DATA_DIR:-}" && -z "${EDGE_INSTALL_ROOT:-}" && -n "${EDGE_DB_PATH:-}" ]]; then
  DATA_DIR="$(dirname "$EDGE_DB_PATH")"
fi
REPORTS_DIR="${EDGE_REPORTS_DIR:-$INSTALL_ROOT/reports}"
BACKUPS_DIR="${EDGE_BACKUPS_DIR:-$INSTALL_ROOT/backups}"
RETENTION_DAYS="${EDGE_BACKUP_RETENTION_DAYS:-14}"
for path in "$DATA_DIR" "$REPORTS_DIR" "$BACKUPS_DIR" "$DATA_DIR"/history.db{,-wal,-shm,-journal}; do
  [[ ! -L "$path" ]] || { echo "Enlace no permitido" >&2; exit 1; }
done
source "$(dirname "${BASH_SOURCE[0]}")/maintenance.sh"
edge_maintenance_lock "$DATA_DIR" || exit 75

STAMP="$(date -u +%Y%m%d-%H%M%S)"
OUT_DIR="$BACKUPS_DIR/$STAMP"

umask 077
mkdir -p "$BACKUPS_DIR"
STAGING_DIR="$(mktemp -d "$BACKUPS_DIR/.pending.XXXXXXXX")"
trap 'rm -rf -- "$STAGING_DIR"' EXIT

if [[ -f "$DATA_DIR/history.db" ]]; then
  edge_snapshot "$DATA_DIR/history.db" "$STAGING_DIR/history.db"
fi

if [[ -d "$REPORTS_DIR" ]]; then
  unexpected=$(find "$REPORTS_DIR" ! -type f ! -type d -print -quit)
  [[ -z "$unexpected" ]] || { echo "Informe no regular" >&2; exit 1; }
  tar --hard-dereference -C "$REPORTS_DIR" -czf "$STAGING_DIR/reports.tar.gz" .
fi

cat > "$STAGING_DIR/manifest.txt" <<MANIFEST
created_at_utc=$(date -u +%FT%TZ)
install_root=$INSTALL_ROOT
data_dir=$DATA_DIR
reports_dir=$REPORTS_DIR
MANIFEST

( cd "$STAGING_DIR" && sha256sum -- [a-z]* > SHA256SUMS )
if [[ -e "$OUT_DIR" ]]; then
  OUT_DIR="$OUT_DIR-${STAGING_DIR##*.}"
fi
mv -T -- "$STAGING_DIR" "$OUT_DIR"

python3 - "$BACKUPS_DIR" "$RETENTION_DAYS" "$INSTALL_ROOT" <<'PY'
import re, shutil, subprocess, sys, time
from pathlib import Path

root, days, install = sys.argv[1:]
if not days.isdecimal():
    raise SystemExit("Invalid retention")
cutoff = time.time() - (int(days) + 1) * 86400
for entry in Path(root).iterdir():
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}(?:-[a-zA-Z0-9]{8})?", entry.name):
        continue
    if entry.is_symlink() or not entry.is_dir() or entry.stat().st_mtime >= cutoff:
        continue
    files = set(entry.iterdir())
    required = {entry / "manifest.txt", entry / "SHA256SUMS"}
    if not required <= files <= required | {entry / "history.db", entry / "reports.tar.gz"}:
        continue
    if any(f.is_symlink() or not f.is_file() for f in files):
        continue
    if f"install_root={install}" not in (entry / "manifest.txt").read_bytes().decode(errors="replace").splitlines():
        continue
    names = sorted(f.name for f in files if f.name != "SHA256SUMS")
    expected = set(subprocess.check_output(
        ["sha256sum", "--", *names], cwd=entry, text=True
    ).splitlines())
    if set((entry / "SHA256SUMS").read_bytes().decode(errors="replace").splitlines()) == expected:
        shutil.rmtree(entry)
PY

echo "$OUT_DIR"
