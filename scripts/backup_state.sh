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
source "$(dirname "${BASH_SOURCE[0]}")/maintenance.sh"
edge_maintenance_lock "$DATA_DIR" || exit 75

STAMP="$(date -u +%Y%m%d-%H%M%S)"
OUT_DIR="$BACKUPS_DIR/$STAMP"

mkdir -p "$BACKUPS_DIR"
STAGING_DIR="$(mktemp -d "$BACKUPS_DIR/.pending.XXXXXXXX")"
trap 'rm -rf -- "$STAGING_DIR"' EXIT

if [[ -f "$DATA_DIR/history.db" ]]; then
  python3 - "$DATA_DIR/history.db" "$STAGING_DIR/history.db" <<'PYTHON'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source, destination = sys.argv[1:]
with closing(sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if ok.lower() != "ok":
            raise SystemExit(f"SQLite integrity_check falló: {ok}")
PYTHON
fi

if [[ -d "$REPORTS_DIR" ]]; then
  tar -C "$REPORTS_DIR" -czf "$STAGING_DIR/reports.tar.gz" .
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

find "$BACKUPS_DIR" -mindepth 1 -maxdepth 1 -type d ! -name '.pending.*' -mtime +"$RETENTION_DAYS" -exec rm -rf {} +

echo "$OUT_DIR"
