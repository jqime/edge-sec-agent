# Consultas experimentales sobre eventos de Cowrie

El [CLI de análisis](../scripts/rag_query.py) combina eventos de [Cowrie](HONEYPOT.md)
y generación de texto con Ollama. La recuperación vectorial es opcional.
La API del agente genera informes por CLI y carece de conexión con este índice.

## Modos de consulta

| Comando | Datos que usa | Efectos |
|---|---|---|
| `ask` con `RAG_TOP_K=0` (predeterminado) | Resumen calculado a partir del log actual | Pide una respuesta al modelo de chat. Omite la búsqueda vectorial. |
| `ingest` | Último MiB del log, hasta 100 eventos recientes | Añade solo textos nuevos en una transacción SQLite. |
| `stats` | Tabla de eventos del índice | Abre la base y puede crearla. Puede indicar cero ante un error de consulta. |
| `ask` con `RAG_TOP_K` de 1 a 5 | Resumen actual y fragmentos del último índice | Calcula el vector de la pregunta, recupera vecinos con sqlite-vec y consulta el modelo. |

La versión 1.4 conserva los vectores existentes si el esquema coincide. Antes de
migrar, copia la base y confirma que se usa el mismo modelo de embeddings.
Un cambio de modelo requiere otro `RAG_DB`. Se deduplica por texto normalizado,
así que dos eventos con el mismo texto se agrupan. El índice crece sin poda
automática. La ventana limita la lectura del log, no el tamaño del índice.

La ventana del log puede avanzar desde la última indexación. Repite `ingest`
para incluir sucesos recientes o actualizar un índice antiguo. Se omite el
campo de contraseña al construir los textos, pero los comandos y otros campos
pueden contener datos sensibles. Protege la base, los mensajes y las respuestas.
Verifica el destino de Ollama antes de enviar datos y contrasta las conclusiones
del modelo con los eventos originales.

## Entorno separado

Se necesitan Python con carga de extensiones SQLite, el paquete `sqlite-vec`,
el cliente `ollama` y un servidor Ollama con los modelos elegidos. El script
importa ambos paquetes incluso si se omite la búsqueda. El entorno del agente
y su copia de `history.db` son independientes de este componente.

Desde la raíz del repositorio, con una cuenta sin privilegios, una ruta de
trabajo privada, acceso de lectura al log de prueba y Ollama configurado,
prepara un entorno aislado. La descarga de modelos requiere red y disco.

```bash
work=$(mktemp -d)
python3 -m venv "$work/venv"
"$work/venv/bin/python" -m pip install sqlite-vec ollama
export RAG_DB="$work/cowrie_vec.db"
ollama pull nomic-embed-text
ollama pull qwen2.5:1.5b
```

En la misma shell, selecciona un log sintético y compara los dos modos.

```bash
read -r -p 'Ruta al log sintético de Cowrie: ' COWRIE_LOG
export COWRIE_LOG
(
  set -e
  test -s "$COWRIE_LOG"
  py="$work/venv/bin/python"
  RAG_TOP_K=0 "$py" scripts/rag_query.py ask "¿Qué eventos aparecen?"
  "$py" scripts/rag_query.py ingest
  "$py" scripts/rag_query.py stats
  RAG_TOP_K=2 "$py" scripts/rag_query.py ask "¿Qué eventos aparecen?"
)
```

Sin los ajustes del ejemplo, `COWRIE_LOG` apunta al log del sensor y `RAG_DB`
a `/opt/edge-sec-agent-rag/cowrie_vec.db`. El esquema espera vectores de 768
dimensiones. Los valores efectivos son `OLLAMA_EMBED=nomic-embed-text`,
`RAG_LLM_MODEL=qwen2.5:1.5b` y `RAG_MAX_TOKENS=220`. Reducir el límite puede
truncar la respuesta. Aumentar el contexto añade trabajo a la CPU.

## Evidencia y límites de memoria

- **17 de octubre de 2026, Orange Pi Zero 3.** El registro describe 3,9 GB de
  RAM sin swap, un pico de uso de 3,0 a 3,4 GB y 73 eventos indexados en unos
  dos minutos. Una pregunta sobre cuatro accesos y cuatro comandos de tres
  orígenes tardó unos tres minutos. La consulta usó `RAG_TOP_K=0`. El ensayo
  documenta generación a partir del resumen. No mide la calidad de la búsqueda
  semántica. Falta el SHA exacto de aquella prueba.
- **14 de diciembre de 2026, Linux x86_64, `a4dcb3e`.** Una prueba aislada
  con sqlite-vec 0.1.9 y vectores sintéticos de 768 dimensiones indexó los
  últimos 100 de 110 eventos y recuperó el evento esperado con `k=1`. Se
  sustituyó la función de embeddings. Quedan fuera la inferencia real con
  Ollama, la precisión del modelo y el consumo actual en ARM64.

Mantener el análisis fuera del proceso web permite decidir cuándo ejecutarlo.
Si comparte equipo con el agente, ambos siguen compitiendo por RAM, CPU y disco.
