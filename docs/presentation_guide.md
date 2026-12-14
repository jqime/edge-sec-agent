# Cómo demostrar Edge Security Agent

Presenta el caso del operador de un nodo ARM64. Quiere saber si responde el
agente, si puede consultar su historial y qué podría recuperar si falla el
almacenamiento. Indica el commit y el entorno de la demostración.

## Demostración de lectura

Desde la propia placa, muestra el servicio y las sondas en este orden.

```bash
systemctl is-active edge-sec-agent
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' http://127.0.0.1:5000/v1/global/health
systemctl list-timers --all 'edge-sec-agent-*'
```

Explica qué aporta cada resultado. Un proceso puede responder mientras SQLite
está ocupado por mantenimiento. Ollama puede degradar la salud global mientras
el informe local sigue disponible. El temporizador de backup indica cuándo se
programa el trabajo. Para afirmar que existe una copia utilizable, comprueba los
componentes de esa copia y documenta un ensayo de restauración aislado.

## Informe y análisis opcional

Para demostrar la generación de informes usa el entorno temporal del
[README](../README.md#quick-start). El modo `--security --json` registra una
medición. El modo `--html` consulta el historial y escribe un archivo. Usa datos sintéticos al enseñar eventos
de Cowrie. Si demuestras el RAG, registra el modelo, la latencia observada y el
resultado de esa consulta.

Cierra con el [registro histórico de la placa](../README.md#reference-deployment)
y la [guía de recuperación](RECOVERY_RUNBOOK.md). Las cifras de rendimiento y
disponibilidad requieren indicar equipo, intervalo y carga de la medición.
