"""Regression tests for the node's periodic jobs and optional vector store."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from src import agent

ROOT = Path(__file__).resolve().parents[1]


def test_wildcard_wins_over_local_binding(monkeypatch):
    rows = [
        "127.0.0.1:5000",
        "[::1]:11434",
        "[::ffff:127.0.0.1]:8888",
        "127.0.0.1:1455",
        "0.0.0.0:1455",
        "*:2222",
        "[::]:2222",
        "192.0.2.1:443",
    ]
    text = "\n".join(f"LISTEN 0 1 {addr} *:*" for addr in rows)
    monkeypatch.setattr(agent, "_run_command", lambda cmd: text)
    ports, external = agent._listener_ports()
    assert ports == ["443", "1455", "2222", "5000", "8888", "11434"]
    assert external == ["443", "1455", "2222"]
    monkeypatch.setenv("EDGE_EXPECTED_TCP_PORTS", "2222, 443")
    assert agent._unexpected_ports(external) == ["1455"]
    assert agent._compute_score(0, external, None, None) == 92
    assert agent._compute_score(0, ["5000", "11434"], None, None) == 84


def test_dropbear_log_and_missing_source(tmp_path, monkeypatch):
    log = tmp_path / "auth.log"
    monkeypatch.setenv("SSH_LOG_PATHS", str(log))
    assert not agent._ssh_logs_readable()
    log.write_text("dropbear: Bad password attempt\ndropbear: Bad PAM password attempt\n")
    assert agent._ssh_logs_readable()
    assert agent._count_ssh_failures() == 2


def test_periodic_job_commits_without_reports_and_honors_recovery(tmp_path):
    db = tmp_path / "history.db"
    reports = tmp_path / "reports"
    env = {
        "PATH": os.defpath,
        "EDGE_DB_PATH": str(db),
        "REPORTS_DIR": str(reports),
        "SECRETS_PATH": str(tmp_path / "missing"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    cmd = [sys.executable, "-m", "src.agent", "--security", "--json"]
    for _ in range(2):
        subprocess.run(cmd, env=env, cwd=ROOT, timeout=30, check=True, capture_output=True)
    (tmp_path / ".edge-restore").mkdir()
    result = subprocess.run(cmd, check=False, env=env, cwd=ROOT, timeout=30, capture_output=True)
    assert result.returncode == 75
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(score) FROM metrics").fetchone() == (2,)
    assert not reports.exists()


def test_units_use_persistent_state_and_unprivileged_sampler():
    cowrie = (ROOT / "systemd/cowrie-alert.service").read_text()
    assert "SECRETS_PATH=/opt/edge-sec-agent/secrets.env" in cowrie
    assert "COWRIE_ALERT_STATE_DIR=/opt/edge-sec-agent/data" in cowrie
    unit = (ROOT / "systemd/edge-sec-agent-sample.service").read_text()
    assert "User=edgesec" in unit and " --security --json" in unit
    assert "EnvironmentFile=-/opt/edge-sec-agent/config/edge-sec-agent.env" in unit
    assert "--security" not in (ROOT / "scripts/health_watchdog.sh").read_text()


def test_incremental_rag_preserves_sanitized_rows_and_rolls_back(tmp_path, monkeypatch):
    pytest.importorskip("sqlite_vec")
    pytest.importorskip("ollama")
    from scripts import rag_query as rag

    log = tmp_path / "events.json"
    monkeypatch.setenv("RAG_DB", str(tmp_path / "index.db"))
    monkeypatch.setenv("COWRIE_LOG", str(log))
    monkeypatch.setattr(rag, "embed", lambda text: [0.1] * 768)
    log.write_text('{"eventid":"cowrie.login.success"}\n')
    rag.cmd_ingest(None)
    db = rag.connect_db()
    assert "cowrie.login.success" in rag.retrieve("login", 1)[0]
    db.close()
    log.write_text('{"eventid":"cowrie.command.input"}\n')
    rag.cmd_ingest(None)
    rag.cmd_ingest(None)
    log.write_text('{"eventid":"cowrie.session.connect"}\n{"eventid":"cowrie.login.failed"}\n')

    def embed(text):
        probe = sqlite3.connect(tmp_path / "index.db", timeout=0)
        probe.execute("BEGIN IMMEDIATE")
        probe.close()
        if "fail" in text:
            raise RuntimeError("offline")
        return [0.2] * 768

    monkeypatch.setattr(rag, "embed", embed)
    with pytest.raises(RuntimeError, match="offline"):
        rag.cmd_ingest(None)
    db = rag.connect_db()
    assert sorted(db.execute("SELECT eventid FROM events")) == [("cowrie.command.input",), ("cowrie.login.success",)]
    db.execute("PRAGMA user_version=99")
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="incompatible"):
        rag.cmd_ingest(None)
