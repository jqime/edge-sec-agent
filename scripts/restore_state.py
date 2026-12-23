"""Offline restore coordinator called by restore_state.sh."""

import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.maintenance import MaintenanceError, lock_file


def copy_database(source: Path, target: Path) -> None:
    if source.stat().st_size == 0:
        raise ValueError(f"Base SQLite vacía: {source}")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        if src.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"SQLite integrity_check falló: {source}")
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)


def restore(backup: Path, data: Path, reports: Path) -> None:
    for path in (
        backup, data, reports, backup / "SHA256SUMS", backup / "history.db",
        backup / "reports.tar.gz", data / "history.db", data / "history.db-wal",
        data / "history.db-shm", data / "history.db-journal",
    ):
        if path.is_symlink():
            raise ValueError("Enlace no permitido")
    with lock_file(data).open("rb") as lock:
        deadline = time.monotonic() + 5
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Mantenimiento: estado ocupado")
                time.sleep(0.05)
        if os.path.lexists(data / ".edge-restore"):
            raise FileExistsError("Mantenimiento: recuperación pendiente")
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=backup, check=True)
        entries = (backup / "SHA256SUMS").read_bytes().splitlines()
        for name in ("history.db", "reports.tar.gz"):
            if (backup / name).exists() and not any(
                line[64:] in (b"  " + name.encode(), b" *" + name.encode()) for line in entries
            ):
                raise ValueError(f"Componente sin checksum: {name}")
        _restore_locked(backup, data, reports)


def _restore_locked(backup: Path, data: Path, reports: Path) -> None:
    source = backup / "history.db"
    archive = backup / "reports.tar.gz"
    target = data / "history.db"
    if reports == data or reports in data.parents or reports in backup.parents or reports == backup:
        raise ValueError("Los directorios de restauración se solapan")
    data.mkdir(parents=True, exist_ok=True)
    state = data / ".edge-restore"
    # Exclusive creation also blocks retries after an interrupted activation.
    state.mkdir(mode=0o700)
    report_work = None
    preserve = False
    try:
        if source.exists():
            copy_database(source, state / "new.db")
            if target.exists():
                copy_database(target, state / "previous.db")
        if archive.exists():
            reports.parent.mkdir(parents=True, exist_ok=True)
            report_work = Path(tempfile.mkdtemp(prefix=".edge-reports-", dir=reports.parent))
            staged = report_work / "new"
            if reports.exists():
                subprocess.run(["cp", "-a", "--", reports, staged], check=True)
            else:
                staged.mkdir()
            with tarfile.open(archive, "r:gz") as tar:
                for item in tar:
                    if not (item.isfile() or item.isdir()) or Path(item.name).is_absolute() or ".." in Path(item.name).parts:
                        raise ValueError("Entrada de informe inválida")
            subprocess.run(["tar", "--no-same-owner", "--no-same-permissions", "-xzf", archive, "-C", staged], check=True)
            owner = reports.stat() if reports.exists() else data.stat()
            for path in [staged, *staged.rglob("*")]:
                if path.is_symlink() or not (path.is_dir() or path.is_file()):
                    raise ValueError("Informe inválido")
                path.chmod(0o700 if path.is_dir() else 0o600)
                if os.geteuid() == 0:
                    os.chown(path, owner.st_uid, owner.st_gid)

        previous_db = target.exists()
        previous_reports = reports.exists()
        (state / "recovery.json").write_text(json.dumps({
            "database": str(target), "reports": str(reports),
            "report_work": str(report_work) if report_work else None,
            "had_database": previous_db, "had_reports": previous_reports,
            "restore_database": source.exists(),
        }))
        preserve = True
        try:
            if report_work:
                if previous_reports:
                    reports.rename(report_work / "previous")
                (report_work / "new").rename(reports)
            if source.exists():
                if os.geteuid() == 0:
                    owner = data.stat()
                    os.chown(state / "new.db", owner.st_uid, owner.st_gid)
                if previous_db:
                    target.chmod(0o600)
                    copy_database(state / "new.db", target)
                else:
                    # Same filesystem; publish only the fully prepared file.
                    os.link(state / "new.db", target)
        except Exception:
            if report_work:
                if not (report_work / "new").exists():
                    reports.rename(report_work / "new")
                if (report_work / "previous").exists():
                    (report_work / "previous").rename(reports)
            preserve = False
            raise
        # Both components now visible. Mark completion before removing recovery copies.
        (state / "committed").touch()
        preserve = False
    finally:
        if preserve:
            print(f"Recuperación manual necesaria: {state}", file=sys.stderr)
        else:
            if report_work:
                shutil.rmtree(report_work)
            shutil.rmtree(state)


if __name__ == "__main__":
    backup, data, reports = (Path(arg).absolute() for arg in sys.argv[1:])
    try:
        restore(backup, data, reports)
    except (MaintenanceError, OSError, sqlite3.Error, tarfile.TarError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Restauración no completada: {exc}")
    print(f"Restore completado desde {backup}")
