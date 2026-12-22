import fcntl
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_new_scripts_have_valid_bash_syntax():
    root = _repo_root()
    scripts = [
        root / "scripts/bootstrap_debian_arm64.sh",
        root / "scripts/backup_state.sh",
        root / "scripts/restore_state.sh",
        root / "scripts/health_watchdog.sh",
        root / "scripts/update_safe.sh",
        root / "install.sh",
    ]
    for script in scripts:
        result = subprocess.run(
            ["bash", "-n", str(script)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, f"{script}: {result.stderr}"


def test_backup_and_restore_roundtrip(tmp_path: Path):
    install_root = tmp_path / "opt"
    data_dir = install_root / "data"
    reports_dir = install_root / "reports"
    backups_dir = install_root / "backups"
    data_dir.mkdir(parents=True)
    reports_dir.mkdir(parents=True)
    backups_dir.mkdir(parents=True)

    db_path = data_dir / "history.db"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE metrics(id INTEGER PRIMARY KEY, score INTEGER)")
    con.commit()
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("INSERT INTO metrics(score) VALUES (99)")
    con.commit()
    assert db_path.with_name("history.db-wal").stat().st_size > 0

    (reports_dir / "report.txt").write_text("ok", encoding="utf-8")

    env = os.environ.copy()
    env["EDGE_INSTALL_ROOT"] = str(install_root)

    unrelated = backups_dir / "20200101-000000"
    unrelated.mkdir()
    (unrelated / "notes").write_text("keep")
    os.utime(unrelated, (1, 1))
    backup_script = _repo_root() / "scripts/backup_state.sh"
    backup_result = subprocess.run(
        [str(backup_script)], env=env, capture_output=True, text=True, check=False
    )
    assert backup_result.returncode == 0, backup_result.stderr
    backup_path = Path(backup_result.stdout.strip())
    assert (backup_path / "SHA256SUMS").exists()
    assert (unrelated / "notes").read_text() == "keep"
    snapshot = tmp_path / "mcp.db"
    subprocess.run(["bash", "-ec", 'source scripts/maintenance.sh; edge_snapshot "$1" "$2"',
                    "test", db_path, snapshot], check=True, cwd=_repo_root())
    with sqlite3.connect(snapshot) as copy:
        assert copy.execute("SELECT score FROM metrics").fetchone() == (99,)

    expired = backups_dir / "20200102-000000"
    backup_path.rename(expired)
    os.utime(expired, (1, 1))
    backup_path = Path(subprocess.check_output([backup_script], env=env, text=True).strip())
    assert not expired.exists() and unrelated.exists()
    con.close()
    db_path.unlink()
    (reports_dir / "report.txt").unlink()

    restore_script = _repo_root() / "scripts/restore_state.sh"
    restore_result = subprocess.run(
        [str(restore_script), str(backup_path)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert restore_result.returncode == 0, restore_result.stderr
    assert db_path.stat().st_mode & 0o777 == 0o600
    assert (reports_dir / "report.txt").stat().st_mode & 0o777 == 0o600

    con = sqlite3.connect(db_path)
    row = con.execute("SELECT score FROM metrics LIMIT 1").fetchone()
    con.close()
    assert row and row[0] == 99
    assert (reports_dir / "report.txt").read_text(encoding="utf-8") == "ok"


def test_update_script_blocks_main_without_explicit_override():
    script = _repo_root() / "scripts/update_safe.sh"
    result = subprocess.run(
        [str(script), "--channel", "main", "--dry-run"], capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert "bloqueada por seguridad" in result.stderr


def test_health_watchdog_restart_path_is_safe_with_mock_restart(tmp_path: Path):
    script = _repo_root() / "scripts/health_watchdog.sh"

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    call_log = tmp_path / "systemctl-calls.log"

    mock_systemctl = bin_dir / "systemctl"
    mock_systemctl.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$*" > "$MOCK_SYSTEMCTL_LOG"\nexit 0\n',
        encoding="utf-8",
    )
    mock_systemctl.chmod(0o755)

    env = os.environ.copy()
    env["EDGE_LIVENESS_URL"] = "http://127.0.0.1:9/unreachable"
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["MOCK_SYSTEMCTL_LOG"] = str(call_log)
    env.pop("EDGE_RESTART_CMD", None)

    result = subprocess.run([str(script)], env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr

    assert call_log.exists(), "mock systemctl no fue invocado"
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert calls == ["restart edge-sec-agent"], f"argumentos inesperados: {calls}"

    script_content = script.read_text(encoding="utf-8")
    for forbidden in ("EDGE_RESTART_CMD", "$RESTART_CMD", "eval", "bash -c", "sh -c"):
        assert forbidden not in script_content, f"prohibido en watchdog: {forbidden}"


@pytest.mark.parametrize("failure", ["backup", "pytest", "restart", "health", ""])
def test_update_restores_checkout_on_failure(tmp_path: Path, failure: str):
    app = tmp_path / "app/current"
    app.mkdir(parents=True)
    (app / "scripts").mkdir()
    (app / "src").mkdir()
    (app / "tests").mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(app), *args], text=True).strip()

    def executable(path: Path, body: str):
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        path.chmod(0o755)

    git("init", "-b", "stable")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    executable(
        app / "scripts/backup_state.sh",
        'git rev-parse HEAD > "$EDGE_INSTALL_ROOT/backup-head"\n'
        '[ "$FAILING_STEP" != backup ] || exit 1\n'
        'test "/proc/self/fd/$EDGE_PARENT_SHARED_FD" -ef '
        '"$EDGE_INSTALL_ROOT/data/.edge-maintenance.lock" || exit 1\n'
        'exec "$REAL_BACKUP_SCRIPT"',
    )
    git("add", ".")
    git("commit", "-m", "original")
    old_sha = git("rev-parse", "HEAD")
    if failure in ("health", ""):
        (app / "requirements.txt").write_text("# synthetic change")
    (app / "src" / "new.py").write_text("value = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "updated")
    new_sha = git("rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "--bare", str(app), str(remote)], check=True)
    git("remote", "add", "origin", str(remote))
    git("reset", "--hard", old_sha)

    tools = tmp_path / "app/venv/bin"
    tools.mkdir(parents=True)
    for name in ("python", "ruff", "mypy", "pytest"):
        executable(tools / name, '[ "$FAILING_STEP" != "${0##*/}" ]')
    executable(
        tools / "pytest",
        'test -z "${EDGE_INSTALL_ROOT:-}" && test -z "${EDGE_DATA_DIR:-}" || exit 1\n'
        'test -z "$EDGE_EXPECTED_SHA" && test -z "$EDGE_HEALTH_URL" || exit 1\n'
        'test -n "$EDGE_DB_PATH" && test -n "$REPORTS_DIR" || exit 1\n'
        'test "$EDGE_DB_PATH" != "$DEPLOYED_DB" || exit 1\n'
        '[ "$FAILING_STEP" != pytest ]',
    )
    executable(
        tools / "systemctl",
        'git rev-parse HEAD >> "$EDGE_INSTALL_ROOT/restarts"\n'
        '[ "$FAILING_STEP" != restart ] || [ "$(git rev-parse HEAD)" = "$OLD_SHA" ]',
    )
    executable(
        tools / "curl",
        'case "$*" in *"/readyz") ;; *) exit 1 ;; esac\n'
        '[ "$FAILING_STEP" != health ] || [ "$(git rev-parse HEAD)" = "$OLD_SHA" ]',
    )
    executable(tools / "sleep", "exit 0")
    # Keep the fake service manager outside the environment being switched.
    mocks = tmp_path / "mocks"
    mocks.mkdir()
    for name in ("sleep", "systemctl", "curl"):
        (tools / name).rename(mocks / name)
    executable(
        mocks / "python3",
        'if [ "$1" = -m ] && [ "$2" = venv ]; then\n'
        '  cp -r "$TOOLS" "$3/bin" && touch "$3/candidate"\n'
        'else exec "$REAL_PYTHON" "$@"; fi',
    )
    env = {
        **os.environ,
        "PATH": f"{mocks}{os.pathsep}{os.environ['PATH']}",
        "TOOLS": str(tools),
        "REAL_PYTHON": sys.executable,
        "EDGE_INSTALL_ROOT": str(tmp_path),
        "FAILING_STEP": failure,
        "DEPLOYED_DB": str(tmp_path / "data/history.db"),
        "EDGE_DB_PATH": str(tmp_path / "data/history.db"),
        "REAL_BACKUP_SCRIPT": str(_repo_root() / "scripts/backup_state.sh"),
        "OLD_SHA": old_sha,
        "EDGE_EXPECTED_SHA": new_sha,
    }
    script = _repo_root() / "scripts/update_safe.sh"
    result = subprocess.run(
        [str(script)], cwd=app, env=env, capture_output=True, text=True, check=False
    )
    assert (tmp_path / "backup-head").read_text().strip() == old_sha
    assert (tools.parent / "candidate").exists() == (not failure)
    assert git("branch", "--show-current") == "stable"
    assert git("rev-parse", "HEAD") == (old_sha if failure else new_sha)
    assert (result.returncode != 0) == bool(failure), result.stderr
    metadata = tmp_path / "data/last_update.json"
    assert metadata.exists() == (not failure)
    if not failure:
        update = json.loads(metadata.read_text())
        assert (update["previous_commit"], update["commit"]) == (old_sha, new_sha)
    restarts = tmp_path / "restarts"
    if failure in ("restart", "health"):
        assert restarts.read_text().splitlines() == [new_sha, old_sha]
    elif failure:
        assert not restarts.exists()


def test_backup_refuses_linked_state_before_lock(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (tmp_path / "data").symlink_to(other)
    proc = subprocess.run(
        [_repo_root() / "scripts/backup_state.sh"],
        env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)}, check=False,
    )
    assert proc.returncode and not list(other.iterdir())


def test_corrupt_database_does_not_publish_backup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "history.db").write_bytes(b"not a database")
    result = subprocess.run(
        [str(_repo_root() / "scripts/backup_state.sh")],
        env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert list((tmp_path / "backups").iterdir()) == []


def test_update_rejects_concurrent_lock_holder(tmp_path):
    app = tmp_path / "app/current"
    (app / ".git").mkdir(parents=True)
    with (tmp_path / "update.lock").open("w") as lock:
        lock.write("sentinel")
        lock.flush()
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [str(_repo_root() / "scripts/update_safe.sh"), "--dry-run"],
            env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)},
            capture_output=True,
            text=True,
            check=False,
        )
    assert (tmp_path / "update.lock").read_text() == "sentinel"
    assert not (tmp_path / "data").exists()
    assert result.returncode != 0
    assert "Ya hay una actualización en curso" in result.stderr


def test_backup_cleans_staging_when_archive_cannot_be_written(tmp_path):
    (tmp_path / "reports").mkdir()
    tools = tmp_path / "bin"
    tools.mkdir()
    tar = tools / "tar"
    tar.write_text("#!/bin/sh\necho 'No space left on device' >&2\nexit 2\n")
    tar.chmod(0o755)
    result = subprocess.run(
        [str(_repo_root() / "scripts/backup_state.sh")],
        env={
            **os.environ,
            "EDGE_INSTALL_ROOT": str(tmp_path),
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "No space left on device" in result.stderr
    assert list((tmp_path / "backups").iterdir()) == []


@pytest.mark.parametrize("payload", [b"not a database", b""])
def test_restore_preserves_existing_database_if_source_invalid(tmp_path, payload):
    import hashlib

    data = tmp_path / "data"
    data.mkdir()
    target = data / "history.db"
    with sqlite3.connect(target) as db:
        db.execute("create table sentinel(value)")
        db.execute("insert into sentinel values (42)")
    backup = tmp_path / "backup"
    backup.mkdir()
    (backup / "history.db").write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (backup / "SHA256SUMS").write_text(f"{digest}  history.db\n")
    result = subprocess.run(
        [str(_repo_root() / "scripts/restore_state.sh"), str(backup)],
        check=False,
        env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)},
        capture_output=True,
    )
    assert result.returncode != 0
    with sqlite3.connect(target) as db:
        assert db.execute("select value from sentinel").fetchone() == (42,)


def test_bad_reports_archive_preserves_database_and_reports(tmp_path):
    import hashlib

    data = tmp_path / "data"
    reports = tmp_path / "reports"
    backup = tmp_path / "backup"
    for path in (data, reports, backup):
        path.mkdir()
    for path, value in ((data, 1), (backup, 2)):
        with sqlite3.connect(path / "history.db") as db:
            db.execute("create table marker(value)")
            db.execute("insert into marker values (?)", (value,))
    (reports / "original").write_text("keep")
    (backup / "reports.tar.gz").write_bytes(b"invalid archive")
    (backup / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in backup.iterdir()
        )
    )
    result = subprocess.run(
        [str(_repo_root() / "scripts/restore_state.sh"), str(backup)],
        env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)},
        capture_output=True,
        check=False,
    )
    assert result.returncode and b"Restore completado" not in result.stdout
    with sqlite3.connect(data / "history.db") as db:
        assert db.execute("select value from marker").fetchone() == (1,)
    assert (reports / "original").read_text() == "keep"


@pytest.mark.parametrize(
    "failure",
    [
        "save_previous_db",
        "stage_reports",
        "move_previous",
        "activate_reports",
        "activate_db",
        "rollback_reports",
        "interrupt",
    ],
)
def test_restore_activation_failures(tmp_path, monkeypatch, failure):
    import tarfile

    from scripts import restore_state as coordinator

    backup, data, reports = (tmp_path / name for name in ("backup", "data", "reports"))
    for directory in (backup, data, reports):
        directory.mkdir()
    for path, value in ((backup, 2), (data, 1)):
        with sqlite3.connect(path / "history.db") as db:
            db.execute("CREATE TABLE marker(value)")
            db.execute("INSERT INTO marker VALUES (?)", (value,))
    (reports / "report").write_text("old")
    replacement = tmp_path / "report"
    replacement.write_text("new")
    with tarfile.open(backup / "reports.tar.gz", "w:gz") as archive:
        archive.add(replacement, arcname="report")

    import hashlib

    (backup / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in backup.iterdir()
        )
    )
    copy_db = coordinator.copy_database
    rename = Path.rename
    run = subprocess.run

    def fail_copy(src, dst):
        if failure == "save_previous_db" and dst.name == "previous.db":
            raise OSError("save_previous_db")
        if dst == data / "history.db":
            if failure == "interrupt":
                raise KeyboardInterrupt
            if failure in ("activate_db", "rollback_reports"):
                raise OSError("activate_db")
        copy_db(src, dst)

    def fail_rename(src, dst):
        if (
            failure == "move_previous"
            and dst.name == "previous"
            or failure == "activate_reports"
            and src.name == "new"
            or failure == "rollback_reports"
            and src.name == "previous"
        ):
            raise OSError(failure)
        return rename(src, dst)

    def fail_stage(cmd, **kwargs):
        if failure == "stage_reports" and cmd[0] == "cp":
            raise OSError("stage_reports")
        return run(cmd, **kwargs)

    monkeypatch.setattr(coordinator, "copy_database", fail_copy)
    monkeypatch.setattr(Path, "rename", fail_rename)
    monkeypatch.setattr(subprocess, "run", fail_stage)
    with pytest.raises(KeyboardInterrupt if failure == "interrupt" else OSError):
        coordinator.restore(backup, data, reports)

    with sqlite3.connect(data / "history.db") as db:
        assert db.execute("SELECT value FROM marker").fetchone() == (1,)
    state = data / ".edge-restore"
    if failure in ("rollback_reports", "interrupt"):
        recovery = json.loads((state / "recovery.json").read_text())
        assert (Path(recovery["report_work"]) / "previous/report").read_text() == "old"
        with sqlite3.connect(state / "previous.db") as db:
            assert db.execute("SELECT value FROM marker").fetchone() == (1,)
        with pytest.raises(FileExistsError):
            coordinator.restore(backup, data, reports)
    else:
        assert not state.exists()
        assert (reports / "report").read_text() == "old"


def test_restore_rejects_unlisted_component(tmp_path):
    import hashlib

    backup = tmp_path / "backup"
    backup.mkdir()
    (backup / "manifest.txt").write_bytes(b"manifest")
    digest = hashlib.sha256(b"manifest").hexdigest()
    (backup / "SHA256SUMS").write_text(f"{digest}  manifest.txt\n")
    (backup / "reports.tar.gz").write_bytes(b"unlisted")
    result = subprocess.run(
        [str(_repo_root() / "scripts/restore_state.sh"), str(backup)],
        env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)},
        capture_output=True,
        check=False,
    )
    assert result.returncode and b"sin checksum" in result.stderr
    assert b"Restore completado" not in result.stdout
    assert not (tmp_path / "reports").exists()


def test_bad_checksum_preserves_both_active_components(tmp_path):
    data = tmp_path / "data"
    reports = tmp_path / "reports"
    data.mkdir()
    reports.mkdir()
    with sqlite3.connect(data / "history.db") as db:
        db.execute("CREATE TABLE sample(value)")
        db.execute("INSERT INTO sample VALUES (7)")
    (reports / "sample").write_text("snapshot")
    env = {
        **os.environ,
        "EDGE_INSTALL_ROOT": str(tmp_path),
        "EDGE_DATA_DIR": str(data),
        "EDGE_REPORTS_DIR": str(reports),
        "LC_ALL": "C",
    }
    saved = subprocess.check_output([_repo_root() / "scripts/backup_state.sh"], env=env, text=True)
    backup = Path(saved.strip())
    (backup / "reports.tar.gz").write_bytes(b"damaged after backup")
    with sqlite3.connect(data / "history.db") as db:
        db.execute("UPDATE sample SET value=9")
    (reports / "sample").write_text("current")
    proc = subprocess.run(
        [_repo_root() / "scripts/restore_state.sh", backup],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0 and "Restore completado" not in proc.stdout
    assert "reports.tar.gz: FAILED" in proc.stdout
    with sqlite3.connect(data / "history.db") as db:
        assert db.execute("SELECT value FROM sample").fetchall() == [(9,)]
    assert (reports / "sample").read_text() == "current"
    assert not (data / ".edge-restore").exists()
