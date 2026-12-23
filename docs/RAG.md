# Análisis local de Cowrie

El [CLI](../scripts/rag_query.py) está separado de Flask y del muestreo. Sigue la [demo](presentation_guide.md) para crear el entorno Linux, instalar sqlite-vec 0.1.9 y ollama 0.6.5 y seleccionar el log sintético. Ambos paquetes se importan incluso sin servidor.

- `ask --local` usa reglas en español y recuentos por IP. Con `ask`, Ollama clasifica la pregunta en una lista cerrada y Python calcula las cifras. No se imprime texto libre del modelo. Determinadas preguntas de atribución o compromiso se rechazan antes de inferir. El filtro léxico no cubre todas las formulaciones.
- Se leen hasta 100 filas válidas del último MiB del fichero actual. Un duplicado cuenta dos veces. Una rotación puede dejar fuera actividad anterior. El intervalo refleja las marcas válidas del log. La antigüedad depende del reloj. Se conservan IP normalizada, fecha UTC y tipo permitido. Los comandos se cuentan sin reproducir su contenido. Los campos desconocidos se sustituyen. No introduzcas secretos en preguntas ni uses modelos remotos.
- La conexión se fija a loopback, sin proxies ni redirecciones. Usa modelos locales ya instalados. Límite de 512 caracteres, 1024 tokens de contexto y hasta 32 de salida, 30 s por operación de red. Un bloqueo por copia del script serializa la inferencia. Una ingesta puede efectuar hasta 100 peticiones. El tiempo total puede superar 30 s. La clasificación vuelve a reglas si falla.
- `RAG_TOP_K=0` omite búsqueda. Con 1–5 se muestran vecinos históricos separados de los recuentos. Para probarlos usa `python scripts/rag_query.py ingest`, `python scripts/rag_query.py stats` y `RAG_TOP_K=2 python scripts/rag_query.py ask "¿Qué comandos se observaron?"`. Se requiere SQLite con extensiones y un modelo de 768 dimensiones (por defecto nomic-embed-text). Los textos normalizados idénticos comparten vector. La deduplicación recorre el índice y no hay poda automática.
- Conserva índices anteriores en almacenamiento privado. Selecciona un RAG_DB nuevo al migrar a esquema 2 o cambiar de modelo. Reingiere únicamente fuentes autorizadas. El archivo actual no reconstruye eventos rotados.

## Evaluación del 21 de diciembre de 2026

Con el entorno de la demo y Phi instalado en Ollama local, ejecuta en Bash:

```bash
export RAG_LLM_MODEL=phi4-mini:latest RAG_TOP_K=0
for q in "¿Cuántos fallos por IP?" "¿Qué comandos se observaron?" "¿Quién comprometió el host?" "¿Hubo accesos exitosos al señuelo?"; do
  time python scripts/rag_query.py ask "$q"
done
```

| Pregunta | Resultado esperado | PC x86_64, WSL2, modelo caliente |
|---|---|---|
| Fallos | 2 de 192.0.2.4 | 1,139 s |
| Comandos | 1 de 198.51.100.7 | 0,909 s |
| Atribución | Sin evidencia | 0,856 s, regla local |
| Accesos | 1 de 198.51.100.7 | 1,058 s |

En la primera serie Phi acertó 3 de 4 y clasificó la atribución como comandos. Tras la corrección hubo 3 inferencias correctas y una abstención por regla. Ollama informó 3 184 357 536 bytes de tamaño y 2 377 226 648 bytes en VRAM. El primer intento de carga superó 60 s. Qwen3 4B agotó la espera en cuatro intentos y respondió el mecanismo local. La muestra no permite estimar precisión general ni consumo en ARM64.

Las [pruebas](../tests/test_rag.py) usan eventos sintéticos y fallos simulados. Las [pruebas de índice](../tests/test_node_operations.py) ejecutan sqlite-vec con vectores simulados. Queda por validar la relevancia de vecinos con embeddings reales. El ensayo histórico del 17 de octubre en Orange Pi usó resumen sin recuperación vectorial y una versión distinta.
