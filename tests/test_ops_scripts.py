import fcntl
import json
import os
import sqlite3
import subprocess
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

    backup_script = _repo_root() / "scripts/backup_state.sh"
    backup_result = subprocess.run(
        [str(backup_script)], env=env, capture_output=True, text=True, check=False
    )
    assert backup_result.returncode == 0, backup_result.stderr
    backup_path = Path(backup_result.stdout.strip())
    assert (backup_path / "SHA256SUMS").exists()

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
        '[ "$FAILING_STEP" != backup ]',
    )
    git("add", ".")
    git("commit", "-m", "original")
    old_sha = git("rev-parse", "HEAD")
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
    for name in ("ruff", "mypy", "pytest"):
        executable(tools / name, '[ "$FAILING_STEP" != "${0##*/}" ]')
    executable(
        tools / "systemctl",
        'git rev-parse HEAD >> "$EDGE_INSTALL_ROOT/restarts"\n'
        '[ "$FAILING_STEP" != restart ] || [ "$(git rev-parse HEAD)" = "$OLD_SHA" ]',
    )
    executable(
        tools / "curl",
        '[ "$FAILING_STEP" != health ] || [ "$(git rev-parse HEAD)" = "$OLD_SHA" ]',
    )
    executable(tools / "sleep", "exit 0")
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "EDGE_INSTALL_ROOT": str(tmp_path),
        "FAILING_STEP": failure,
        "OLD_SHA": old_sha,
    }
    script = _repo_root() / "scripts/update_safe.sh"
    result = subprocess.run(
        [str(script)], cwd=app, env=env, capture_output=True, text=True, check=False
    )
    assert (tmp_path / "backup-head").read_text().strip() == old_sha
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
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [str(_repo_root() / "scripts/update_safe.sh"), "--dry-run"],
            env={**os.environ, "EDGE_INSTALL_ROOT": str(tmp_path)},
            capture_output=True,
            text=True,
            check=False,
        )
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
