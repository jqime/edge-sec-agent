# Arquitectura de un agente de nodo único

La instalación nativa reúne la API, los recolectores, la base y los informes en un
host Linux. El administrador gestiona el acceso remoto y el almacenamiento externo.
El flujo básico funciona con Python y SQLite. Se pueden consultar el
[diagrama del README](../README.md#architecture) y su [versión en texto](architecture.txt).

## Del arranque a la primera medición

1. [systemd](../systemd/edge-sec-agent.service) ejecuta Gunicorn como `edgesec` con dos
   workers en loopback. [WSGI](../wsgi.py) importa la aplicación Flask. La unidad
   restringe el sistema de archivos con `ProtectSystem=strict`, `ProtectHome=true` y
   excepciones de escritura para datos, informes, copias y logs.
2. Al importar [database.py](../src/database.py), cada proceso inicializa SQLite.
   El código crea la tabla si falta, añade columnas conocidas al esquema existente
   y elimina mediciones de más de 30 días. Abrir la aplicación puede modificar el
   estado. Para una demostración usa la [configuración temporal](../README.md#quick-start).
3. El panel consulta la salud global y las métricas cada 30 segundos. Las peticiones
   de lectura calculan señales del host. El historial crece cuando se ejecuta una
   operación que llama a `insert_metric`.
4. Gunicorn atiende las rutas de informes lanzando [scripts/sec-agent](../scripts/sec-agent)
   como subproceso, con un límite de 30 segundos. El formato de chat entrega una
   única respuesta JSON. El texto de la pregunta no activa el análisis RAG.

| Operación normal | Persistencia observable |
|---|---|
| `GET /api/metrics`, `GET /metrics` y sondas | El muestreo en vivo no añade filas al historial. |
| `edge-sec-agent-sample.timer` | Una medición cada 15 minutos mediante la CLI en modo JSON. |
| `scripts/sec-agent --security` | Inserta una fila y guarda un informe de texto. |
| `scripts/sec-agent --security --json` | Inserta una fila e imprime JSON con `report_path: null`. |
| `scripts/sec-agent --html` | Genera HTML con recomendaciones y medias diarias de hasta siete días. La muestra actual no se inserta en SQLite. |
| `POST /ask` y `POST /v1/chat/completions` | Invocan el informe por CLI. Con una petición ordinaria se registra una medición y se guarda texto. Comprueba también el cuerpo de la respuesta. |

La escritura de la fila precede al guardado del texto. Un error posterior puede
dejar la medición sin su informe. Los nombres de informe tienen resolución de un
segundo. Dos escrituras del mismo formato en el mismo segundo pueden coincidir.

## Cómo interpretar las señales

El [recolector](../src/agent.py) busca patrones de fallo SSH en los archivos
de `SSH_LOG_PATHS` (por defecto `/var/log/auth.log` y `/var/log/secure`). El valor refleja los ficheros legibles en el momento de la
consulta. La rotación altera el recuento. Comprueba el formato de los logs del
servidor SSH instalado, especialmente con Dropbear o registros solo en journald.

La puntuación parte de 100 y resta penalizaciones acotadas por fallos SSH, puertos
TCP, temperatura y RAM. Cada puerto con alguna escucha fuera de loopback
resta ocho puntos hasta un máximo de 40, salvo que figure en
`EDGE_EXPECTED_TCP_PORTS` (lista vacía por defecto). Un puerto que escucha
también en todas las interfaces sigue contando. La lista identifica números
de puerto, sin comprobar qué proceso los ocupa. El firewall y la red
determinan la exposición real. En `/api/metrics`, `ssh_logs_readable` indica
si existe al menos un archivo de autenticación legible. La API puede usar un [resumen de Dropbear](OPERATIONS.md#resumen-de-autenticación-en-dietpi)
sin acceder al journal. El campo `ssh_source` distingue el resumen, los archivos y la ausencia de cobertura. Compara los valores anteriores a 1.4 con cautela.

En [sec_web.py](../src/sec_web.py), cada worker conserva su propia caché y sus
contadores. Al alternar entre workers, dos lecturas consecutivas de un contador
pueden bajar aunque siga activo el proceso principal.

| Señal | Interpretación y límites |
|---|---|
| `/livez` | Respuesta del proceso HTTP. El watchdog solo comprueba esta ruta. |
| `/readyz` | Abre la base en modo de lectura y consulta `PRAGMA quick_check`. Caché de 30 s. La entrada al bloqueo de mantenimiento se comprueba antes de consultar la caché. |
| `/v1/global/health` | Devuelve 503 si falla SQLite u Ollama, la CPU alcanza 70 °C o la RAM llega al 90 %. El sondeo de Ollama consulta `/api/tags` y se conserva 15 s. |
| `/metrics` | Publica el tiempo de vida del worker, último tiempo de respuesta, peticiones, errores 5xx, espacio libre y tamaño del archivo principal de SQLite, entre otras señales. Excluye del tamaño los archivos WAL y SHM. |
| `/api/honeypot/summary` | Revisa `available` además del HTTP 200. La respuesta incluye IP de origen y recuentos. La caché dura 30 s. |

La salud global obtiene el uptime del host de `/proc/uptime`. Sus campos
`device` y `environment` son constantes de la aplicación. Identifica el equipo
con el sistema operativo. Las métricas leen la revisión desde `last_update.json`
con una caché de 15 s. Contrástala con el checkout y el proceso activo.
La puntuación y los bloqueos de Fail2Ban se reutilizan cinco segundos en salud
y Prometheus. Un cero puede reflejar sensores o permisos ausentes. Los fallos
SSH se consultan en el JSON de `/api/metrics`.

## Decisiones de ingeniería y costes

| Problema | Mecanismo y límite |
|---|---|
| Dos workers abren una base nueva | La transición a WAL reintenta la contención temporal durante unos diez segundos. Los errores de formato se propagan. SQLite sigue serializando escrituras. [Regresión](../tests/test_database_startup.py) |
| Copiar datos mientras SQLite usa WAL | La API de backup incorpora transacciones confirmadas. El archivo de informes se crea después. Para coordinar ambos instantes hay que pausar a los productores. [Implementación](../scripts/backup_state.sh) |
| Activar archivos y base sin una transacción común | Se preparan copias privadas, se renombran informes y se activa SQLite al final. El marcador permite detener el acceso cooperativo ante una interrupción. Un fallo de energía exige evidencia adicional. [Restaurador](../scripts/restore_state.py) |
| Limitar el consumo en ARM64 | El informe básico calcula reglas locales. El [análisis de Cowrie](RAG.md) usa un entorno separado y puede consumir buena parte de la memoria disponible en la placa. |
| Validar cambios antes de aceptarlos | El actualizador cambia el checkout en uso y ejecuta pruebas antes del reinicio. Esto requiere espacio, tiempo, herramientas de desarrollo y confianza en el código entrante. [Procedimiento](OPERATIONS.md#actualización-automática-segura-opt-in) |

El disco es un punto único de fallo. La poda de SQLite y la política de copias
no limitan el volumen de informes activos. Mide el espacio disponible y reserva
capacidad para duplicar temporalmente la base y los informes durante la recuperación.

## Interfaces de confianza

- El [proxy nativo](../nginx_agent.conf) aplica TLS, Basic Auth y límites por IP.
  La aplicación en loopback confía en los clientes locales. Una sesión SSH por
  Tailscale y una petición HTTPS atraviesan controles distintos.
- La API consulta el log de [Cowrie](HONEYPOT.md) si tiene acceso. El notificador
  y el [CLI experimental](../scripts/rag_query.py) lo leen por separado.
  `RAG_TOP_K=0` utiliza un resumen de eventos. La búsqueda vectorial requiere
  un índice generado con `ingest` y un valor positivo.
- Los scripts de `mcp_tools/` son utilidades independientes. Comprueba sus
  dependencias y rutas antes de ejecutarlos. El [backup auxiliar](../mcp_tools/backup)
  copia archivos del sistema y la base directamente, puede incluir material
  sensible y carece del formato de restauración del agente. Mantén su
  `EDGE_BACKUP_DIR` separado de `EDGE_BACKUPS_DIR` para evitar que su limpieza
  de archivos `*.tar.gz` alcance las copias del agente.
- La [demostración Compose](../docker-compose.yml) usa un solo worker y comprueba
  la ruta raíz. Persiste `/app/data` y el volumen TLS. Los informes carecen de
  un volumen específico y la planificación de systemd pertenece al host nativo.

## Evidencia y límites

Registros históricos con alcance acotado. Esta revisión documental del
14 de diciembre de 2026 se realizó fuera del dispositivo.

| Fecha y entorno | Resultado registrado |
|---|---|
| 17 oct 2026 · Orange Pi | [Cowrie](HONEYPOT.md) registró eventos de prueba y Telegram respondió a una solicitud. El [ensayo RAG](RAG.md) usó un resumen sin recuperación semántica. Falta una revisión exacta atribuible a esas mediciones. |
| 9 dic 2026 · DietPi, `2a0c6bd` | El [README anterior](https://github.com/jqime/edge-sec-agent/blob/8f5c313/README.md) registró sondas HTTP, comprobaciones de copia y apertura compartida del bloqueo. |
| 13 dic 2026 · Debian 13 ARM64 emulado, `77d64a8` | Instalación sin firewall en disco nuevo, segunda ejecución, pruebas con datos sintéticos y actualización desde `2a0c6bd`. Un 503 inducido provocó rollback del código. Se comprobó la respuesta de la versión anterior y la persistencia de los datos de control. |
| 14 dic 2026 · Orange Pi Zero 3, DietPi | En la [ventana registrada](https://github.com/jqime/edge-sec-agent/blob/660284041bf6c2ce600e53cb5ce2cd7a41e56708/README.md#deployment-verification) de `2a0c6bd` a `3b49d31` pasaron 94 pruebas aisladas como `edgesec`. La [CI manual de stable](https://github.com/jqime/edge-sec-agent/actions/runs/49261910518) pasó en las dos arquitecturas. Se validó la copia antes del cambio y se compararon mediciones e informes después. Las sondas, métricas y resumen de Cowrie respondieron 200. El proxy respondió 401 sin credenciales. `root` y `edgesec` abrieron el mismo inodo en compartido. |
| 14 dic 2026 · seguimiento | Se registraron 95 casos superados en un clon temporal en la placa con el entorno del actualizador tras la [corrección de pruebas](https://github.com/jqime/edge-sec-agent/pull/33). La [promoción #34](https://github.com/jqime/edge-sec-agent/pull/34) solo cambió README y pruebas respecto a `3b49d31`. La promoción en GitHub no acredita una actualización de la placa. |
| 14 dic 2026 · Linux x86_64, `a4dcb3e` | En un clon desechable se recuperaron tres filas y dos informes tras alterarlos. Gunicorn volvió a arrancar y respondió 200 en vida, preparación y métricas. La salud global devolvió 503 sin Ollama antes y después. |

La [CI de main](https://github.com/jqime/edge-sec-agent/actions/runs/49263496532)
corresponde a `6602840`. La [promoción](https://github.com/jqime/edge-sec-agent/pull/34)
produjo `a4dcb3e` en `stable` con el mismo árbol Git. El ensayo local cubre el proceso
web y los datos. Una reconstrucción integral de DietPi, la restauración en la
placa, la disponibilidad continua y la recuperación tras corte eléctrico siguen
pendientes de comprobación.
