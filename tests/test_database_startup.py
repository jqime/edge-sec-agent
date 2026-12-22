"""Simulate simultaneous first imports while another connection has SQLite busy."""

import multiprocessing
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from unittest.mock import patch

import pytest


def test_reopen_after_writer_exits_with_uncommitted_transaction(tmp_path):
    path = tmp_path / "history.db"
    env = {**os.environ, "EDGE_DB_PATH": str(path), "EDGE_DATA_DIR": str(tmp_path)}
    # Keep one connection open so the last close cannot checkpoint the committed row.
    writer = """
import os
from src import database

db = database._get_conn()
database.insert_metric(score=72)
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE metrics SET score=0")
os._exit(17)
"""
    proc = subprocess.run([sys.executable, "-c", writer], env=env, timeout=20, check=False)
    assert proc.returncode == 17
    assert (tmp_path / "history.db-wal").stat().st_size > 32
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT score FROM metrics").fetchall() == [(72,)]
        db.execute("BEGIN IMMEDIATE")
        db.rollback()


def _start_worker(path, pipe):
    os.environ["EDGE_DB_PATH"] = str(path)
    os.environ["EDGE_DATA_DIR"] = str(path.parent)
    connect = sqlite3.connect
    notified = False

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            nonlocal notified
            try:
                return super().execute(sql, *args, **kwargs)
            except sqlite3.OperationalError:
                if sql == "PRAGMA journal_mode=WAL" and not notified:
                    notified = True
                    pipe.send("busy")
                raise

    def open_db(*args, **kwargs):
        kwargs.update(factory=Connection, timeout=0)
        return connect(*args, **kwargs)

    try:
        with patch.object(sqlite3, "connect", open_db):
            from src import database  # initialization happens on first import
        database.insert_metric(score=42)
        pipe.send("ready")
    except sqlite3.Error as exc:
        pipe.send(str(exc))


@pytest.mark.parametrize("attempt", range(4))
def test_workers_can_start_when_wal_conversion_is_temporarily_busy(tmp_path, attempt):
    path = tmp_path / f"history-{attempt}.db"
    ctx = multiprocessing.get_context("spawn")
    pipes = [ctx.Pipe() for _ in range(2)]
    workers = [ctx.Process(target=_start_worker, args=(path, child)) for _, child in pipes]
    holder = sqlite3.connect(path)
    try:
        holder.execute("CREATE TABLE sentinel(value)")
        holder.execute("INSERT INTO sentinel VALUES (7)")
        for worker in workers:
            worker.start()
        for parent, _ in pipes:
            assert parent.poll(15) and parent.recv() == "busy"
        holder.commit()
        for parent, _ in pipes:
            assert parent.poll(15) and parent.recv() == "ready"
        with closing(sqlite3.connect(path)) as check:
            assert check.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            assert check.execute("SELECT value FROM sentinel").fetchall() == [(7,)]
            assert check.execute("SELECT score FROM metrics").fetchall() == [(42,), (42,)]
    finally:
        holder.close()
        for worker in workers:
            if worker.pid is not None:
                worker.join(2)
                if worker.is_alive():
                    worker.kill()
                    worker.join(2)
        for parent, child in pipes:
            parent.close()
            child.close()


def test_busy_connection_is_closed_before_retry(tmp_path, monkeypatch):
    from src import database

    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "history.db"))
    with closing(sqlite3.connect(database.DB_PATH)) as holder:
        holder.execute("CREATE TABLE sample(value)")
        holder.execute("BEGIN IMMEDIATE")
        connect = sqlite3.connect
        opened = []

        def observe(*args, **kwargs):
            if opened:
                with pytest.raises(sqlite3.ProgrammingError):
                    opened[0].execute("SELECT 1")
                holder.rollback()
            opened.append(connect(*args, **kwargs))
            return opened[-1]

        with patch.object(sqlite3, "connect", observe), closing(database._get_conn()) as conn:
            assert len(opened) == 2
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
