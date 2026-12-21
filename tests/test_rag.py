"""Synthetic Cowrie evaluation. No real network or credentials."""

from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("ollama")
pytest.importorskip("sqlite_vec")
from scripts import rag_query as rag


def test_questions_rotation_and_private_index(tmp_path, monkeypatch, capsys):
    log = tmp_path / "log"
    rows = Path(__file__).with_name("cowrie.jsonl").read_text()
    log.write_text(rows)
    monkeypatch.setenv("COWRIE_LOG", str(log))
    monkeypatch.setenv("RAG_DB", str(tmp_path / "index.db"))
    monkeypatch.setenv("RAG_TOP_K", "0")

    def ask(question, local=True):
        rag.cmd_ask(SimpleNamespace(question=question, local=local))
        result = capsys.readouterr().out
        assert "SECRET_SYNTH" not in result
        return result

    assert "fallos: 2 (cowrie.login.failed) 192.0.2.4=2" in ask("¿Fallos por IP?")
    assert "comandos: 1" in ask("¿Qué comandos se observaron?")
    assert "Sin evidencia" in ask("¿Quién comprometió el host?")
    monkeypatch.setattr(rag, "classify", lambda question: "comandos")
    assert "Sin evidencia" in ask("¿Quién comprometió el host?", local=False)
    log.write_text(rows * 2 + '{"eventid":"SECRET_SYNTH","src_ip":"SECRET_SYNTH"}')
    assert "accesos: 2" in ask("accesos")
    texts = []
    monkeypatch.setattr(rag, "embed", lambda text: texts.append(text) or [0.0] * 768)
    rag.cmd_ingest(None)
    assert len(texts) == 5 and "SECRET_SYNTH" not in str(texts)
    db = rag.connect_db()
    assert "SECRET_SYNTH" not in str(db.execute("SELECT * FROM events").fetchall())
    db.close()
    log.rename(tmp_path / "log.1")
    log.touch()
    assert "Sin evidencia" in ask("resumen")


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionError(), ValueError(), None])
def test_model_failure_keeps_counts(error, monkeypatch, capsys):
    monkeypatch.setenv("COWRIE_LOG", str(Path(__file__).with_name("cowrie.jsonl")))
    monkeypatch.setenv("RAG_TOP_K", "0")

    def chat(**kwargs):
        assert "SECRET_SYNTH" not in str(kwargs)
        if error:
            raise error
        return {"message": {"content": ""}}

    monkeypatch.setattr(rag.CLIENT, "chat", chat)
    rag.cmd_ask(SimpleNamespace(question="fallos"))
    result = capsys.readouterr().out
    assert "Clasificación local" in result and "fallos: 2" in result
    assert "SECRET_SYNTH" not in result
