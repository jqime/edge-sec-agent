"""Root-owned systemd preflight. Run with /usr/bin/python3 -I outside the checkout."""

import os
import re
import sys
from pathlib import Path


def check(path):
    info = path.lstat()
    if info.st_uid or info.st_mode & 0o022 or path.is_symlink():
        raise SystemExit(f"Ruta insegura: {path}. Migre desde una fuente verificada.")


def verify(root):
    if not root.is_absolute() or ".." in root.parts or root == Path("/"):
        raise SystemExit("Destino inválido")
    for path in [*reversed(root.parents), root]:
        if os.path.lexists(path):
            check(path)
    if os.path.lexists(root / ".git"):
        raise SystemExit("Instalación heredada. Migre a app/current.")
    for name in ("backups", "update.lock", "secrets.env"):
        if os.path.lexists(root / name):
            check(root / name)
    for name in ("data", "reports", "logs"):
        path = root / name
        if path.is_symlink() or (path.exists() and path.stat().st_mode & 0o027):
            raise SystemExit(f"Directorio privado requerido: {path}")
    app = root / "app"
    for base in (app, root / "config"):
        if not os.path.lexists(base):
            continue
        check(base)
        pending = [base]
        while pending:
            for path in pending.pop().iterdir():
                if path.is_symlink():
                    target = os.readlink(path)
                    if path.parent == app and re.fullmatch(
                        r"venv|env\.[a-zA-Z0-9]{8}\.previous", path.name
                    ) and re.fullmatch(
                        re.escape(str(app)) + r"/env\.[a-zA-Z0-9]{8}", target
                    ) and Path(target).is_dir():
                        continue
                    if path.parent.parent == app and path.parent.name != "current":
                        if path.name == "lib64" and target == "lib":
                            continue
                    if (path.parent.parent.parent == app and path.parent.name == "bin"
                            and path.parent.parent.name != "current"):
                        if re.fullmatch(r"python(3(\.\d+)?)?", path.name) and re.fullmatch(
                            r"(/usr/bin/)?python(3(\.\d+)?)?", target
                        ):
                            continue
                check(path)
                if path.is_dir():
                    pending.append(path)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
