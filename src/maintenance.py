"""Linux advisory maintenance gate for one edge state directory."""

import fcntl
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
from threading import local

_local = local()
PROJECT = Path(__file__).resolve().parents[1]


class MaintenanceError(RuntimeError):
    pass


def data_directory() -> Path:
    if value := os.environ.get("EDGE_DATA_DIR"):
        return Path(value)
    if value := os.environ.get("EDGE_INSTALL_ROOT"):
        return Path(value) / "data"
    if value := os.environ.get("EDGE_DB_PATH"):
        return Path(value).resolve().parent
    if PROJECT.parts[-2:] == ("app", "current"):
        return PROJECT.parent.parent / "data"
    return PROJECT / "data"


def lock_file(data: Path) -> Path:
    data.mkdir(parents=True, exist_ok=True)
    path = data / ".edge-maintenance.lock"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDONLY, 0o644)
    except FileExistsError:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise MaintenanceError(f"Archivo de bloqueo inválido: {path}")
    else:
        try:
            os.fchmod(fd, 0o644)
        finally:
            os.close(fd)
    return path


@contextmanager
def shared():
    if getattr(_local, "active", False):
        yield
        return
    data = data_directory()
    try:
        file = lock_file(data).open("rb")
    except OSError as exc:
        raise MaintenanceError("Bloqueo de mantenimiento inaccesible") from exc
    with file:
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise MaintenanceError("Restauración en curso") from exc
        if os.path.lexists(data / ".edge-restore"):
            raise MaintenanceError("Recuperación pendiente")
        _local.active = True
        try:
            yield
        finally:
            _local.active = False


if __name__ == "__main__":
    print(lock_file(Path(sys.argv[1]) if len(sys.argv) > 1 else data_directory()))
