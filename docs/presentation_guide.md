# Cinco minutos con un nodo aislado

Prepara un clon limpio de main en Linux con Bash, Git, Python 3.10+ y venv. Ejecuta los bloques en la misma terminal. El entorno de prueba queda en un directorio temporal privado. No se inicia el sensor, el envío de alertas ni un puerto público.

```bash
set -eu
git rev-parse HEAD
work=$(mktemp -d)
python3 -m venv "$work/env"
source "$work/env/bin/activate"
pip install -q -r requirements.txt sqlite-vec==0.1.9 ollama==0.6.5
export EDGE_INSTALL_ROOT="$work/node" COWRIE_LOG="$PWD/tests/cowrie.jsonl"
unset EDGE_DATA_DIR EDGE_REPORTS_DIR EDGE_BACKUPS_DIR EDGE_DB_PATH
export SECRETS_PATH="$work/none" EDGE_SECRETS_PATH="$work/none"
export EDGE_LAST_UPDATE_FILE="$work/none"
export SSH_LOG_PATHS="$work/none" RAG_DB="$work/index.db"
```

**0–1 min.** Un operador necesita separar la salud de la API de la integridad del historial. El cliente Flask recorre las rutas reales en el proceso. Las métricas describen el entorno de la demo. La muestra guardada es sintética.

```bash
python - <<'PY'
import os, sqlite3
from src.sec_web import app
client = app.test_client()
for route in ("/livez", "/readyz", "/metrics"):
    result = client.get(route)
    assert result.status_code == 200
    print(route, result.status_code)
print(next(x for x in result.text.splitlines() if x.startswith("edge_sec_security_score ")))
with sqlite3.connect(os.environ["EDGE_INSTALL_ROOT"] + "/data/history.db") as db:
    db.execute("INSERT INTO metrics(timestamp,score) VALUES(datetime('now'),72)")
PY
```

**1–3 min.** Un señuelo registra dos rechazos de una IP y un acceso aceptado desde otra. Una orden enviada al señuelo no acredita que se ejecutara en el host. Enseña las referencias, el intervalo UTC y la abstención.

```bash
python scripts/rag_query.py ask --local "¿Cuántos fallos por IP?"
python scripts/rag_query.py ask --local "¿Hubo accesos exitosos al señuelo?"
python scripts/rag_query.py ask --local "¿Quién comprometió el host?"
```

**3–4 min.** Copia SQLite, valida SHA-256 y restaura en otra raíz. Compara los registros e integridad sin sobrescribir el origen.

```bash
backup=$(scripts/backup_state.sh)
(cd "$backup" && sha256sum -c SHA256SUMS)
EDGE_INSTALL_ROOT="$work/recovered" scripts/restore_state.sh "$backup"
python - "$work" <<'PY'
import sqlite3, sys
def read(name):
    with sqlite3.connect(f"file:{sys.argv[1]}/{name}/data/history.db?mode=ro", uri=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return db.execute("SELECT * FROM metrics ORDER BY id").fetchall()
assert read("node") == read("recovered") and len(read("node")) == 1
print("Recuperada una fila idéntica")
PY
```

**4–5 min.** Explica por qué el servicio carece de escritura en el código, por qué la copia local comparte el fallo del disco y qué valida el rollback de CI. Cierra distinguiendo disponibilidad observada, pérdida de datos tolerable y tiempo real de recuperación.

**Opcional con Ollama local y modelo instalado.** Repite las cuatro preguntas de [evaluación](RAG.md) sin `--local`. La línea de categoría identifica la inferencia. Si falla, la CLI indica que aplicó reglas. El índice histórico necesita además un modelo de embeddings de 768 dimensiones.
