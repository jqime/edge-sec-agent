# Sourced by Bash entry points. The open descriptor lives until the shell exits.
edge_maintenance_lock() {
  local helper lock_path
  helper="$(dirname "${BASH_SOURCE[0]}")/../src/maintenance.py"
  lock_path="$(python3 "$helper" "$@")" || return 1
  edge_state_dir="${lock_path%/*}"
  if [[ "${EDGE_PARENT_SHARED_FD:-}" =~ ^[0-9]+$ && "/proc/self/fd/$EDGE_PARENT_SHARED_FD" -ef "$lock_path" ]]; then
    edge_lock_fd="$EDGE_PARENT_SHARED_FD"
  else
    exec {edge_lock_fd}<"$lock_path" || return 1
  fi
  if ! flock -s -n "$edge_lock_fd"; then
    echo "Mantenimiento: estado ocupado." >&2
    return 1
  fi
  if [[ -e "${lock_path%/*}/.edge-restore" || -L "${lock_path%/*}/.edge-restore" ]]; then
    echo "Mantenimiento: recuperación pendiente." >&2
    return 1
  fi
}

edge_snapshot() {
  python3 - "$1" "$2" <<'PYTHON'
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
}
