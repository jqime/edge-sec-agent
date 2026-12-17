import fcntl
import json
import multiprocessing
import os
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import restore_state
from src.maintenance import MaintenanceError, lock_file, shared

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.run(args, cwd=ROOT, capture_output=True, timeout=10, check=False)


def pause_restore(backup, data, reports, pipe):
    original_copy = restore_state.copy_database
    original_flock = fcntl.flock

    def observe_lock(fd, mode):
        try:
            original_flock(fd, mode)
        except BlockingIOError:
            pipe.send("waiting")
            raise

    def pause(source, target):
        if target == data / "history.db":
            pipe.send("activating")
            pipe.recv()
        original_copy(source, target)

    with (
        patch.object(fcntl, "flock", observe_lock),
        patch.object(restore_state, "copy_database", pause),
    ):
        restore_state.restore(backup, data, reports)


def receive(pipe, expected):
    while pipe.poll(8):
        event = pipe.recv()
        if event == expected:
            return
        assert event == "waiting"
    pytest.fail(f"Timed out waiting for {expected}")


@pytest.mark.parametrize("interrupt", [False, True])
def test_restore_excludes_clients_across_activation(tmp_path, monkeypatch, interrupt):
    data = tmp_path / "data"
    reports = tmp_path / "reports"
    for path in (data, reports):
        path.mkdir()
    monkeypatch.setenv("EDGE_INSTALL_ROOT", str(tmp_path))
    monkeypatch.setenv("EDGE_DATA_DIR", str(data))
    monkeypatch.setenv("EDGE_DB_PATH", str(data / "history.db"))
    monkeypatch.setenv("EDGE_REPORTS_DIR", str(reports))
    with sqlite3.connect(data / "history.db") as db:
        db.execute("create table marker(value)")
        db.execute("insert into marker values (2)")
    (reports / "report").write_text("new")
    backup = run("scripts/backup_state.sh")
    assert backup.returncode == 0, backup.stderr
    source = Path(backup.stdout.decode().strip())
    with sqlite3.connect(data / "history.db") as db:
        db.execute("update marker set value=1")
    (reports / "report").write_text("old")
    # Spawn a fresh interpreter so the worker cannot inherit the shared lock.
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    worker = ctx.Process(target=pause_restore, args=(source, data, reports, child))
    with shared():
        worker.start()
        receive(parent, "waiting")
        assert not (data / ".edge-restore").exists()
        with sqlite3.connect(data / "history.db") as db:
            db.execute("insert into marker values (99)")
    try:
        receive(parent, "activating")
        state = data / ".edge-restore"
        with sqlite3.connect(state / "previous.db") as db:
            assert db.execute("select value from marker").fetchall() == [(1,), (99,)]
        for cmd in [
            ["bash", "mcp_tools/show_history"],
            ["bash", "mcp_tools/custom-report", "daily"],
            ["bash", "mcp_tools/backup"],
            ["scripts/backup_state.sh"],
            [sys.executable, "-m", "src.agent", "--security", "--json"],
        ]:
            result = run(*cmd)
            assert result.returncode == 75, result.stderr
        with pytest.raises(MaintenanceError), shared():
            pytest.fail("reader admitted between activations")
        if interrupt:
            worker.kill()
        else:
            parent.send("resume")
        worker.join(8)
        assert not worker.is_alive()
        if interrupt:
            assert state.exists()
            assert run("scripts/backup_state.sh").returncode == 75
            with pytest.raises(MaintenanceError, match="pendiente"), shared():
                pytest.fail("interrupted restore admitted reader")
            # Rehearse the offline manual rollback described in RECOVERY_RUNBOOK.
            journal = json.loads((state / "recovery.json").read_text())
            work = Path(journal["report_work"])
            reports.rename(work / "interrupted")
            (work / "previous").rename(reports)
            with (
                sqlite3.connect(state / "previous.db") as previous,
                sqlite3.connect(data / "history.db") as active,
            ):
                assert previous.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                previous.backup(active)
            state.rename(tmp_path / "recovery-evidence")
            with shared(), sqlite3.connect(data / "history.db") as db:
                assert db.execute("SELECT value FROM marker").fetchall() == [(1,), (99,)]
                assert (reports / "report").read_text() == "old"
            assert run("scripts/backup_state.sh").returncode == 0
        else:
            assert worker.exitcode == 0
            with shared(), sqlite3.connect(data / "history.db") as db:
                assert db.execute("select value from marker").fetchall() == [(2,)]
                assert (reports / "report").read_text() == "new"
            later = run("scripts/backup_state.sh")
            assert later.returncode == 0
            with tarfile.open(Path(later.stdout.decode().strip()) / "reports.tar.gz") as archive:
                assert archive.extractfile("./report").read() == b"new"
    finally:
        if worker.is_alive():
            worker.kill()
        worker.join(8)


def test_stable_read_only_lock_under_private_umask(tmp_path, monkeypatch):
    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    previous = os.umask(0o077)
    try:
        path = lock_file(tmp_path)
    finally:
        os.umask(previous)
    inode = path.stat().st_ino
    assert path.stat().st_mode & 0o777 == 0o644
    path.chmod(0o444)
    with shared():
        assert path.stat().st_ino == inode
    assert path.stat().st_mode & 0o777 == 0o444


def test_http_reads_fail_closed_but_liveness_responds(tmp_path, monkeypatch):
    from src.sec_web import app

    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    (tmp_path / ".edge-restore").mkdir()
    with app.test_client() as client:
        for path in ("/readyz", "/metrics", "/v1/global/health"):
            result = client.get(path)
            assert result.status_code == 503
            assert "pendiente" in result.json["error"]
        assert client.get("/livez").status_code == 200


def test_restore_busy_times_out_before_checksums(tmp_path):
    data = tmp_path / "data"
    with lock_file(data).open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_SH)
        result = subprocess.run(
            ["scripts/restore_state.sh", str(tmp_path / "missing")],
            cwd=ROOT,
            env={**os.environ, "EDGE_DATA_DIR": str(data)},
            timeout=10,
            capture_output=True,
            check=False,
        )
    assert result.returncode and b"estado ocupado" in result.stderr
    assert not (data / ".edge-restore").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="permission denial requires unprivileged user")
def test_unreadable_lock_refuses_access(tmp_path, monkeypatch):
    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    path = lock_file(tmp_path)
    path.chmod(0)
    try:
        with pytest.raises(MaintenanceError, match="inaccesible"), shared():
            pytest.fail("unreadable lock admitted client")
    finally:
        path.chmod(0o644)
