#!/usr/bin/env python3
"""RAG ligero sobre los logs del honeypot Cowrie (Fase 2, aislado).

NO forma parte de la API de producción (src/). Se ejecuta con el venv
dedicado /opt/edge-sec-agent-rag/venv, que incluye sqlite-vec y el cliente
ollama. Usa Ollama (modelo de embeddings + LLM) en lugar de PyTorch para no
comprometer la RAM de la Orange Pi (0 swap).

Uso:
    rag_query.py ingest            # añade eventos de cowrie.json en la BD vectorial
    rag_query.py ask "pregunta"    # recupera eventos y pregunta al LLM
    rag_query.py stats             # nº de eventos indexados

Variables de entorno:
    COWRIE_LOG       ruta al cowrie.json (default /opt/cowrie/.../cowrie.json)
    RAG_DB           ruta a la base SQLite (default /opt/edge-sec-agent-rag/cowrie_vec.db)
    OLLAMA_EMBED     modelo de embeddings (default nomic-embed-text)
    RAG_TOP_K        nº de fragmentos semánticos (default 0 = solo digest, más rápido)
    RAG_LLM_MODEL    modelo de chat (default qwen2.5:1.5b)
    RAG_MAX_TOKENS   tope de tokens a generar (default 220; CPU ~1.3 tok/s)
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import deque
from pathlib import Path

import ollama
import sqlite_vec

_DEFAULT_COWRIE_LOG = "/opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json"
_DEFAULT_DB = "/opt/edge-sec-agent-rag/cowrie_vec.db"
_INDEX_VERSION = 1
_EVENT_LIMIT = 100
_LOG_READ_LIMIT = 1024 * 1024
_FIELD_LIMIT = 160


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value else default


def _log_path() -> str:
    return _env("COWRIE_LOG", _DEFAULT_COWRIE_LOG)


def _db_path() -> str:
    return _env("RAG_DB", _DEFAULT_DB)


def connect_db() -> sqlite3.Connection:
    db_file = _db_path()
    Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_file)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    return db


def ensure_schema(db: sqlite3.Connection) -> None:
    schema = (
        "CREATE VIRTUAL TABLE events USING vec0("
        "embedding float[768], "
        "+eventid text, +src_ip text, +ts text, +content text)"
    )
    version = db.execute("PRAGMA user_version").fetchone()[0]
    row = db.execute("SELECT sql FROM sqlite_master WHERE name='events'").fetchone()
    if version not in (0, _INDEX_VERSION) or (row and row[0] != schema):
        raise ValueError("Índice incompatible. Conserva la base y selecciona otro RAG_DB.")
    if not row:
        db.execute(schema)


def read_events(path: str) -> list[dict]:
    events: deque[dict] = deque(maxlen=_EVENT_LIMIT)
    try:
        with open(path, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - _LOG_READ_LIMIT))
            tail = fh.read(_LOG_READ_LIMIT)
            if size > _LOG_READ_LIMIT:
                tail = tail.partition(b"\n")[2]
            for line in tail.decode("utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        events.append(event)
                except (ValueError, RecursionError):
                    continue
    except FileNotFoundError:
        sys.exit(f"[rag_query][ERROR] log no encontrado: {path}")
    return list(events)


def event_to_text(event: dict) -> str:
    timestamp = str(event.get("timestamp", "?"))[:_FIELD_LIMIT]
    event_id = str(event.get("eventid", "?"))[:_FIELD_LIMIT]
    parts = [f"[{timestamp}] {event_id}"]
    for field in ("src_ip", "username", "input", "version"):
        value = event.get(field)
        if value:
            parts.append(f"{field}={str(value)[:_FIELD_LIMIT]}")
    return " ".join(parts)


def embed(text: str) -> list[float]:
    model = _env("OLLAMA_EMBED", "nomic-embed-text")
    response = ollama.embeddings(model=model, prompt=text)
    return response["embedding"]


def cmd_ingest(_args: argparse.Namespace) -> None:
    path = _log_path()
    events = read_events(path)
    if not events:
        sys.exit(f"[rag_query] sin eventos en {path}")
    db = connect_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        ensure_schema(db)
        # Match the bounded input against legacy rows without rebuilding vectors.
        pending = {event_to_text(event): event for event in events}
        for (content,) in db.execute("SELECT content FROM events"):
            pending.pop(content, None)
        db.commit()
        vectors = {text: sqlite_vec.serialize_float32(embed(text)) for text in pending}
        if vectors:
            db.execute("BEGIN IMMEDIATE")
            ensure_schema(db)
            # Another writer may have indexed the same events during inference.
            for (content,) in db.execute("SELECT content FROM events"):
                vectors.pop(content, None)
        indexed = 0
        for text, vector in vectors.items():
            event = pending[text]
            db.execute(
                "INSERT INTO events(embedding, eventid, src_ip, ts, content) VALUES (?, ?, ?, ?, ?)",
                (
                    vector,
                    str(event.get("eventid", "")),
                    str(event.get("src_ip", "")),
                    str(event.get("timestamp", "")),
                    text,
                ),
            )
            indexed += 1
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute(f"PRAGMA user_version = {_INDEX_VERSION}")
        db.commit()
    finally:
        db.close()
    print(f"[rag_query] indexados {indexed} eventos de {path}")


def cmd_stats(_args: argparse.Namespace) -> None:
    db = connect_db()
    try:
        total = db.execute("SELECT count(*) FROM events").fetchone()[0]
    except sqlite3.OperationalError:
        total = 0
    db.close()
    print(f"[rag_query] eventos indexados: {total} | db={_db_path()}")


def build_digest(events: list[dict]) -> str:
    ip_counts: dict[str, int] = {}
    for event in events:
        ip = str(event.get("src_ip", "?"))[:45]
        ip_counts[ip] = ip_counts.get(ip, 0) + 1
    lines = ["RESUMEN REAL DEL HONEYPOT:"]
    lines.append("Eventos por IP: " + ", ".join(f"{ip}={c}" for ip, c in sorted(ip_counts.items())))
    for event_id, label in (
        ("cowrie.login.success", "Logins exitosos"),
        ("cowrie.command.input", "Comandos ejecutados"),
    ):
        matching = [event for event in events if event.get("eventid") == event_id]
        if matching:
            lines.append(f"{label} ({len(matching)}; hasta 10 recientes):")
            lines.extend(f"  - {event_to_text(event)}" for event in matching[-10:])
    return "\n".join(lines)


def retrieve(question: str, k: int) -> list[str]:
    db = connect_db()
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != _INDEX_VERSION:
            sys.exit("[rag_query][ERROR] índice sin actualizar; ejecuta 'ingest'")
        rows = db.execute(
            "SELECT eventid, src_ip, ts, content, distance FROM events "
            "WHERE embedding MATCH ? ORDER BY distance LIMIT ?",
            (sqlite_vec.serialize_float32(embed(question)), k),
        ).fetchall()
    except sqlite3.OperationalError as exc:
        sys.exit(f"[rag_query][ERROR] índice vacío o inválido ({exc}); ejecuta 'ingest'")
    finally:
        db.close()
    return [row[3] for row in rows]


def cmd_ask(args: argparse.Namespace) -> None:
    question = args.question
    k = max(0, min(5, int(_env("RAG_TOP_K", "0"))))
    events = read_events(_log_path())
    if not events and k == 0:
        sys.exit("[rag_query] sin eventos recientes en el log")
    digest = build_digest(events)
    contexts = retrieve(question, k) if k > 0 else []
    model = _env("RAG_LLM_MODEL", "qwen2.5:1.5b")
    system = (
        "Eres un analista de ciberseguridad. Responde en español, en un máximo de 4 frases, "
        "usando SOLO el RESUMEN y los fragmentos. Enumera las IPs y los comandos "
        "relevantes que aparezcan. Si no hay datos suficientes, dilo. No inventes nada."
    )
    user = (
        f"{digest}\n\nFragmentos relevantes:\n"
        + "\n".join(f"- {c}" for c in contexts)
        + f"\n\nPregunta: {question}"
    )
    response = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        options={"num_predict": int(_env("RAG_MAX_TOKENS", "220")), "temperature": 0.2},
    )
    print(response["message"]["content"].strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG ligero sobre logs de Cowrie")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ingest", help="añade eventos nuevos sin reemplazar el índice")
    sub.add_parser("stats", help="muestra el nº de eventos indexados")
    ask = sub.add_parser("ask", help="pregunta al LLM sobre los eventos")
    ask.add_argument("question", help="pregunta en lenguaje natural")
    args = parser.parse_args()

    handlers = {"ingest": cmd_ingest, "stats": cmd_stats, "ask": cmd_ask}
    handlers[args.command](args)


if __name__ == "__main__":
    main()
