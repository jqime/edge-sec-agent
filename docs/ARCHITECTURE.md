# Arquitectura y decisiones de diseño

## Servicio principal

Nginx puede recibir solicitudes HTTPS y reenviarlas a Gunicorn en
`127.0.0.1:5000`. Gunicorn ejecuta Flask bajo systemd como el usuario `edgesec`.
La CLI y la API comparten los recolectores de métricas y la persistencia SQLite.

Las rutas de chat llaman a `sec-agent --security`. El agente calcula una
puntuación a partir de los fallos SSH, los puertos en escucha, la temperatura y
la RAM, escribe la medición en SQLite y devuelve un informe. La API entrega ese
informe como JSON en una sola respuesta.

`/livez` comprueba si el proceso HTTP responde. `/v1/global/health` informa del
hardware, Ollama y SQLite. `/readyz` comprueba la disponibilidad de SQLite independientemente de Ollama. `/metrics` expone datos para Prometheus y
`/api/honeypot/summary` resume los eventos de Cowrie.

## Análisis local de Cowrie

El [RAG de Cowrie](RAG.md) corre bajo demanda con un entorno Python separado.
Lee los eventos recientes de Cowrie y genera un resumen con Ollama. Si se
habilita la búsqueda semántica, usa `nomic-embed-text` y SQLite con
`sqlite-vec`. El análisis se ejecuta en CPU y su latencia depende del tamaño
del contexto y de la carga de la placa.

## Despliegue

El despliegue de referencia en DietPi usa systemd y un entorno virtual Python.
El [manual de operaciones](OPERATIONS.md) describe sus rutas, unidades,
actualizaciones y copias de seguridad.

La autenticación HTTP reside en el proxy Nginx. La API y las herramientas que acceden a SQLite o a los informes usan un bloqueo cooperativo. El restaurador lo adquiere en modo exclusivo. Los clientes externos requieren una ventana de mantenimiento. El [runbook de recuperación](RECOVERY_RUNBOOK.md) describe la activación y la reversión.
