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
    RAG_MAX_TOKENS   tope de tokens a generar (default 32)
"""

from __future__ import annotations

import argparse
import fcntl
import ipaddress
import re
from collections import Counter
from datetime import datetime, timezone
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
_INDEX_VERSION = 2
_EVENT_LIMIT = 100
_LOG_READ_LIMIT = 1024 * 1024
LABELS = {
    "fallos": "cowrie.login.failed",
    "accesos": "cowrie.login.success",
    "comandos": "cowrie.command.input",
    "conexiones": "cowrie.session.connect",
}
CLIENT = ollama.Client(host="http://127.0.0.1:11434", timeout=30, trust_env=False,
                       follow_redirects=False)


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
    if version not in (0, _INDEX_VERSION) or (row and (version != _INDEX_VERSION or row[0] != schema)):
        raise ValueError("Índice incompatible. Conserva la base y selecciona otro RAG_DB.")
    if not row:
        db.execute(schema)
        db.execute(f"PRAGMA user_version = {_INDEX_VERSION}")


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
                        events.append(clean(event))
                except (ValueError, RecursionError):
                    continue
    except FileNotFoundError:
        sys.exit(f"[rag_query][ERROR] log no encontrado: {path}")
    if size > _LOG_READ_LIMIT or len(events) == _EVENT_LIMIT:
        print("Ventana posiblemente truncada (1 MiB / 100 eventos).", file=sys.stderr)
    return list(events)


def clean(event: dict) -> dict:
    kind = event.get("eventid")
    try:
        ip = str(ipaddress.ip_address(str(event.get("src_ip")).split("%")[0]))
    except ValueError:
        ip = "?"
    try:
        raw = str(event.get("timestamp"))
        stamp = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
        if stamp.tzinfo is None:
            raise ValueError
        ts = stamp.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        ts = "?"
    return {"eventid": kind if kind in LABELS.values() else "otro", "src_ip": ip, "timestamp": ts}


def event_to_text(event: dict) -> str:
    return "[{timestamp}] {eventid} src_ip={src_ip}".format(**event)

def embed(text: str) -> list[float]:
    model = _env("OLLAMA_EMBED", "nomic-embed-text")
    response = CLIENT.embeddings(model=model, prompt=text)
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
        # Match the bounded input without rebuilding vectors.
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


def retrieve(question: str, k: int) -> list[str]:
    db = connect_db()
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != _INDEX_VERSION:
            raise ValueError("Índice incompatible")
        rows = db.execute(
            "SELECT eventid, src_ip, ts FROM events WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (sqlite_vec.serialize_float32(embed(question)), k),
        ).fetchall()
        return [event_to_text(clean(dict(eventid=e, src_ip=i, timestamp=t))) for e, i, t in rows]
    finally:
        db.close()


def classify(question: str) -> str:
    categories = [*LABELS, "resumen", "desconocido"]
    response = CLIENT.chat(
        model=_env("RAG_LLM_MODEL", "qwen2.5:1.5b"),
        messages=[
            {"role": "system", "content": (
                "Clasifica la consulta sobre Cowrie. fallos = autenticación rechazada, "
                "accesos = login aceptado en el señuelo, comandos = órdenes observadas, "
                "conexiones = sesiones iniciadas, resumen = actividad general o por IP. "
                "Para compromiso real, atribución, predicciones u otros usa desconocido."
            )},
            {"role": "user", "content": question},
        ],
        format={"type": "string", "enum": categories},
        options={"num_predict": min(32, max(1, int(_env("RAG_MAX_TOKENS", "32")))),
                 "temperature": 0, "num_ctx": 1024},
    )
    label = json.loads(response["message"]["content"])
    if label not in categories:
        raise ValueError("Respuesta inválida")
    return label


def cmd_ask(args: argparse.Namespace) -> None:
    question = args.question.strip()
    if not 0 < len(question) <= 512:
        sys.exit("Pregunta requerida, máximo 512 caracteres")
    events = read_events(_log_path())
    if not events:
        print("Sin evidencia reciente en el log.")
        return
    times = sorted(datetime.fromisoformat(e["timestamp"]) for e in events if e["timestamp"] != "?")
    print(f"Cowrie · {len(events)} filas del archivo actual. No demuestra compromiso del host.")
    if times:
        age = datetime.now(timezone.utc) - times[-1]
        print(f"UTC {times[0]} a {times[-1]} · antigüedad {age.days} días")
    if len(times) != len(events):
        print("Hay eventos sin fecha fiable.")
    if re.search(r"compromet|compromiso|atribuci|identidad|autor real|predice|mañana", question, re.I):
        print("Sin evidencia suficiente para responder.")
        return
    rules = {"fallos": "fall|rechaz", "comandos": "comando|órdenes",
             "accesos": "acceso|éxito|exitos", "conexiones": "conexi",
             "resumen": "resumen|por ip|eventos|actividad"}
    label = next((key for key, pattern in rules.items() if re.search(pattern, question, re.I)),
                 "desconocido")
    if not getattr(args, "local", False):
        try:
            label = classify(question)
            print(f"Ollama · categoría {label}")
        except Exception as exc:
            print(f"Ollama sin respuesta válida ({type(exc).__name__}). Clasificación local.")
    if label == "desconocido":
        print("Sin evidencia suficiente para responder.")
    else:
        for key in LABELS if label == "resumen" else [label]:
            matches = [e for e in events if e["eventid"] == LABELS[key]]
            counts = Counter(e["src_ip"] for e in matches)
            print(f"{key}: {len(matches)} ({LABELS[key]})", *[f"{i}={n}" for i, n in sorted(counts.items())])
    if getattr(args, "local", False):
        return
    k = max(0, min(5, int(_env("RAG_TOP_K", "0"))))
    if k:
        try:
            rows = retrieve(question, k)
            print("Índice histórico, puede estar desactualizado. Fuera del recuento:", *rows or ["vacío"], sep="\n")
        except Exception:
            print("Índice o embeddings no disponibles. Verifica modelo, versión e ingest.")

def main() -> None:
    parser = argparse.ArgumentParser(description="RAG ligero sobre logs de Cowrie")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ingest", help="añade eventos nuevos sin reemplazar el índice")
    sub.add_parser("stats", help="muestra el nº de eventos indexados")
    ask = sub.add_parser("ask", help="pregunta al LLM sobre los eventos")
    ask.add_argument("question", help="pregunta en lenguaje natural")
    ask.add_argument("--local", action="store_true", help="sin Ollama ni índice")
    args = parser.parse_args()
    os.umask(0o077)

    handlers = {"ingest": cmd_ingest, "stats": cmd_stats, "ask": cmd_ask}
    if getattr(args, "local", False) or args.command == "stats":
        handlers[args.command](args)
        return
    with open(__file__, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Análisis en curso. Usa ask --local.")
        try:
            handlers[args.command](args)
        except Exception:
            sys.exit("Comprueba índice compatible, permisos y modelo local de Ollama.")


if __name__ == "__main__":
    main()
