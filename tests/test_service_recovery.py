"""Start real Gunicorn workers on an isolated Unix socket after offline recovery."""

import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def ready(path):
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(3)
        link.connect(str(path))
        link.sendall(b"GET /readyz HTTP/1.0\r\nHost: localhost\r\n\r\n")
        response = http.client.HTTPResponse(link)
        response.begin()
        assert response.status == 200 and json.load(response)["sqlite_ok"]


@pytest.mark.integration
def test_offline_service_recovery(tmp_path):
    db = tmp_path / "data/history.db"
    reports = tmp_path / "reports"
    reports.mkdir()
    report = reports / "proof.txt"
    report.write_text("before")
    env = {
        "PATH": os.defpath,
        "HOME": str(tmp_path),
        "EDGE_INSTALL_ROOT": str(tmp_path),
        "EDGE_DB_PATH": str(db),
        "REPORTS_DIR": str(reports),
        "SECRETS_PATH": str(tmp_path / "missing"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    def run(*cmd):
        return subprocess.check_output(cmd, cwd=ROOT, env=env, text=True, timeout=30).strip()

    run(sys.executable, "-m", "src.agent", "--security", "--json")
    with sqlite3.connect(db) as conn:
        original = list(conn.iterdump())
    conn.close()
    backup = run("scripts/backup_state.sh")
    report.write_text("after")
    run(sys.executable, "-m", "src.agent", "--security", "--json")
    run("scripts/restore_state.sh", backup)
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "-w",
            "2",
            "-b",
            "unix:" + str(tmp_path / "api.sock"),
            "--chdir",
            str(ROOT),
            "wsgi:app",
        ],
        cwd=tmp_path,
        env=env,
    )
    try:
        # Gunicorn resolves relative socket paths after chdir. Use the private state directory.
        for _ in range(150):
            if (tmp_path / "api.sock").exists() or server.poll() is not None:
                break
            time.sleep(0.1)
        ready(tmp_path / "api.sock")
        with sqlite3.connect(db) as conn:
            assert list(conn.iterdump()) == original
            assert conn.execute("pragma integrity_check").fetchone() == ("ok",)
        conn.close()
        assert report.read_text() == "before"
    finally:
        server.terminate()
        server.wait(timeout=12)
