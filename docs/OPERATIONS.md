# Operación del agente en Debian y DietPi ARM64

La [instalación nativa](SETUP.md) usa las unidades de [systemd/](../systemd/).
Las rutas y frecuencias siguientes describen sus valores de referencia.
Comprueba las unidades instaladas, los ajustes locales y el último resultado
antes de sacar conclusiones sobre un equipo concreto.

## Integridad de la instalación

Aplicable a la versión 1.5.0 tras promoción. Antes de ejecutar cualquier script privilegiado, usa una copia nueva en un directorio exclusivo de root, verifica el remoto, el SHA aprobado y la integridad del checkout desde esa copia. Revisa con `namei -l` los padres de la instalación, del verificador, del origen local si existe y de las unidades. Comprueba ACL y permisos efectivos. Usa Python del sistema.

```bash
sudo /usr/bin/python3 -I /usr/local/libexec/edge-verify.py /opt/edge-sec-agent
```

En una instalación anterior sin verificador usa `scripts/verify_install.py` desde la copia nueva verificada. Si falla, detén la intervención y prepara una ventana. No ejecutes el actualizador heredado ni confíes en safe.directory. El verificador revisa padres, app, Git, venv y config, admite enlaces de Python del entorno y el cambio de entorno del actualizador. Las unidades root lo llaman antes de sus scripts. Mantén también las unidades, EnvironmentFile, drop-ins y el propio verificador en ubicaciones de confianza. No confíes en el preflight para sanear un entorno ya comprometido.

1. Ensaya primero en un nodo aislado. En la ventana autorizada, pausa timers, escritores y servicios, conserva unidades y configuración, y captura SQLite e informes con herramientas verificadas. Guarda el original fuera de la ruta activa junto con sus permisos y comprueba la copia fuera del dispositivo.
2. Instala desde el clon de root en una raíz vacía, con SHA fijado y sin firewall. Archiva antes las unidades antiguas que entren en conflicto. El instalador inicia servicios. Detenlos antes de restaurar. Revisa manualmente cada ajuste y excluye código, .git, hooks y venv antiguos.
3. Sigue [recuperación](RECOVERY_RUNBOOK.md). Comprueba propietario del usuario de servicio, directorios de datos, informes y logs 0700, SQLite y ficheros privados 0600, backups root 0700. Verifica WAL y SHM al abrir la base. Comprueba lectura y escritura con la identidad real y denegación de escritura en app, config y backups. Reactiva por etapas y contrasta recuentos, sondas, muestreo y copia.
4. Si falla, para el candidato y conserva su estado. Recupera la revisión anterior desde fuente verificada con la copia previa en una raíz limpia. Mantén desactivadas las tareas privilegiadas inseguras. No recuperes permisos inseguros ni mezcles escrituras nuevas con el historial anterior.

Los TXT/HTML se conservan hasta que el operador los archive. Cada copia comprime todo reports, por lo que su coste crece con el volumen acumulado. Mide con `du -sh` y la duración de la unidad. La poda de filas a 30 días y la rotación de copias son independientes.

## Directorios y permisos

| Bajo `/opt/edge-sec-agent/` | Uso |
|---|---|
| `app/current` y `app/venv` | Checkout y entorno Python. El actualizador ejecuta código de ambos como root. Restringe su escritura a administradores de confianza. |
| `config/edge-sec-agent.env` | Configuración de las unidades principales. Al crearse pertenece a `root:edgesec` con modo 0640. |
| `secrets.env` | Fichero opcional separado. Limita la lectura a la cuenta que lo necesita y mantenlo fuera de Git. |
| `data/` | `history.db`, bloqueo de mantenimiento, posible marcador de recuperación y metadatos de actualización. |
| `reports/`, `backups/`, `logs/` | Directorios persistentes. El instalador reserva backups a root (0700). El servicio puede escribir en data, reports y logs. |

Gunicorn usa `ProtectHome=true`. Mantén las rutas fuera de `/root`.
La aplicación admite `REPORTS_DIR` antes de `EDGE_REPORTS_DIR`. Los scripts de
backup y restauración usan `EDGE_REPORTS_DIR` y buscan `history.db` bajo el
directorio de datos. Cambiar solo `EDGE_DB_PATH` o `REPORTS_DIR` puede separar la
aplicación de sus copias. Comprueba también `EDGE_INSTALL_ROOT` y `EDGE_DATA_DIR`.
Una invocación por shell no carga automáticamente el entorno de la unidad.

## Servicios y diagnóstico

| Unidad | Comportamiento previsto |
|---|---|
| `edge-sec-agent.service` | Gunicorn como `edgesec` en `127.0.0.1:5000`, dos workers y reinicio ante fallo. |
| `edge-sec-agent-health.timer` | A los dos minutos del arranque y cada dos minutos. El [watchdog](../scripts/health_watchdog.sh) intenta reiniciar la API si falla `/livez`. |
| `edge-sec-agent-backup.timer` | Cada hora con hasta cinco minutos de retardo aleatorio. |
| `edge-sec-agent-sample.timer` | Como `edgesec`, a los tres minutos del arranque y cada 15 minutos. Inserta una muestra sin generar informes. |
| `edge-sec-agent-update.timer` | Diario con hasta treinta minutos de retardo aleatorio. Requiere activación explícita. |
| `edge-firewall.service` | Aplica reglas al arrancar si se instala y habilita. |
| `cowrie-alert.timer` | Opcional, cada minuto tras el primer disparo. [Configuración independiente](HONEYPOT.md). |

El instalador habilita los temporizadores de salud, muestreo y copia. El watchdog, las copias y la
actualización se ejecutan como root. Una tarea `oneshot` puede estar inactiva
después de completarse correctamente. Inspecciona la hora y el resultado.

```bash
systemctl show edge-sec-agent.service -p FragmentPath -p WorkingDirectory -p User -p MainPID
systemctl list-timers --all 'edge-sec-agent-*'
systemctl is-enabled edge-sec-agent-update.timer
systemctl is-active edge-sec-agent-update.timer
systemctl show edge-sec-agent-{health,backup,sample,update}.service \
  -p Id -p Result -p ExecMainStatus -p ExecMainExitTimestamp -p ConditionResult
journalctl -u edge-sec-agent-backup.service -u edge-sec-agent-update.service -n 20 --no-pager
```

Ante un fallo, comprueba primero el proceso y después las dependencias.

```bash
for path in livez readyz v1/global/health; do
  curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' "http://127.0.0.1:5000/$path"
done
curl -fsS --max-time 10 http://127.0.0.1:5000/metrics
```

- Si falla `/livez`, revisa el journal de la API, el proceso y el listener.
- Si solo falla la preparación de SQLite, busca un mantenimiento en curso,
  el marcador `data/.edge-restore`, permisos y espacio libre. Sigue el
  [procedimiento de recuperación](RECOVERY_RUNBOOK.md) antes de retirar un marcador.
- Si falla la salud global con SQLite listo, revisa Ollama, temperatura y RAM.
  Comprueba [los límites y las cachés](ARCHITECTURE.md#cómo-interpretar-las-señales).
- Para medir disponibilidad, registra también huecos de muestreo y reinicios.
  Una consulta correcta o el uptime de un worker no acreditan 24 horas continuas.

## Muestreo y migración a 1.4

El actualizador solo cambia el checkout. Tras validar el nuevo código, revisa
las diferencias con las unidades instaladas. Para añadir el muestreo a una
instalación estándar donde aún faltan ambas unidades, ejecuta desde `app/current`:

```bash
sudo systemd-analyze verify systemd/edge-sec-agent-sample.{service,timer}
sudo cp -n systemd/edge-sec-agent-sample.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now edge-sec-agent-sample.timer
systemctl show edge-sec-agent-sample.service -p Result -p ExecMainExitTimestamp
sudo sqlite3 -readonly /opt/edge-sec-agent/data/history.db 'SELECT count(*), max(timestamp) FROM metrics;'
```

El timestamp es UTC. La tarea tiene un límite de 60 segundos y comparte el
bloqueo de mantenimiento. Si la restauración está activa, omite la escritura
y sale con código 75. Un equipo apagado no recupera muestras perdidas.
Antes de volver a una versión anterior, desactiva el temporizador con
`systemctl disable --now edge-sec-agent-sample.timer`, espera al servicio
y recupera las unidades y la configuración anteriores.

Para ajustar la puntuación, define `EDGE_EXPECTED_TCP_PORTS` en
`config/edge-sec-agent.env` tras verificar cada servicio. El cambio se aplica
al siguiente arranque de la API y al siguiente muestreo. La lista no cambia
las reglas de red. Conserva una copia del fichero antes de modificarlo.

### Dropbear opcional

La [plantilla de Fail2Ban](../deploy/fail2ban/edge-dropbear.local) presupone
Dropbear en TCP 2222, journald y el filtro de la distribución. Comprueba el
filtro con registros sintéticos, conserva una segunda vía administrativa y
verifica la configuración con `fail2ban-client -t` antes de recargarla.
Comprueba `fail2ban-client get dropbear journalmatch` y una nueva sesión SSH.
Para revertir, retira solo la plantilla añadida en `/etc/fail2ban/jail.d/`,
valida y recarga Fail2Ban. El instalador no activa esta opción.

### Resumen de autenticación en DietPi

Con Dropbear y su jail activos, la unidad opcional publica solo dos recuentos
y la hora monotónica en `/run/edge-sec-auth/summary.json`. Usa un ejecutable
administrado por root fuera del checkout. Instala desde un árbol de confianza
tras comparar las unidades con cualquier personalización existente.

```bash
sudo install -d -m 755 /usr/local/libexec/edge-sec-agent
sudo install -m 644 scripts/dropbear_summary.py /usr/local/libexec/edge-sec-agent/
sudo systemd-analyze verify deploy/fail2ban/edge-sec-auth.{service,timer}
sudo cp -n deploy/fail2ban/edge-sec-auth.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now edge-sec-auth.timer
sudo systemctl start edge-sec-auth.service
systemctl show edge-sec-auth.service -p Result -p ExecMainExitTimestamp
curl -fsS http://127.0.0.1:5000/api/metrics
```

Comprueba `ssh_source` y la marca del resumen. Se actualiza cada dos minutos
y caduca a los cinco. Cuenta intentos de contraseña fallidos y usuarios
inexistentes entre hasta 1.000 líneas recientes de Dropbear de los últimos
15 minutos de este arranque. Los intervalos se solapan. El segundo contador
es el número de IP bloqueadas actualmente en la jail. El usuario web conserva
sus permisos originales. Al actualizar, revisa por separado la copia del script
y las unidades. Para suspender el resumen, usa
`systemctl disable --now edge-sec-auth.timer` y deja que caduque la muestra.

## Copia puntual

En el layout estándar, arranca la tarea y comprueba su resultado y el directorio
UTC publicado en el journal. Evita solaparla con otras tareas de mantenimiento.

```bash
sudo systemctl start edge-sec-agent-backup.service
systemctl show edge-sec-agent-backup.service -p Result -p ExecMainStatus
journalctl -u edge-sec-agent-backup.service -n 10 --no-pager
```

El [script](../scripts/backup_state.sh) prepara la copia en `.pending.*` y
publica el directorio terminado. La retención predeterminada conserva al menos
14 días completos. Solo retira directorios fechados con manifiesto de esta
instalación, archivos conocidos y sumas válidas. MCP retira sus propios archivos tras siete días completos si la suma lateral coincide.

La copia incluye las transacciones confirmadas de SQLite en WAL. Los informes se
archivan después. Para obtener un punto de corte común, detén los productores.
[Verifica los componentes y ensaya la recuperación](RECOVERY_RUNBOOK.md#5-restaurar-datos-persistentes)
en un entorno aislado. Conserva una copia independiente fuera del dispositivo.

## Actualización automática segura (opt-in)

### Antes de cambiar el checkout

Revisa el origen Git, el SHA de destino, las diferencias de dependencias y las
unidades. Reserva una ventana sin peticiones de informes ni trabajos concurrentes.
El agente puede seguir ejecutando código cargado de la revisión anterior mientras
el CLI ya lee el nuevo checkout. El bloqueo compartido solo excluye restauraciones.

Desde Bash, con las rutas estándar y un checkout de confianza, revisa la revisión instalada y simula la actualización.

```bash
app=/opt/edge-sec-agent/app/current
sudo git -C "$app" rev-parse HEAD
sudo git -C "$app" ls-remote origin refs/heads/stable
sudo "$app/scripts/update_safe.sh" --channel stable --dry-run
```

La simulación comprueba el estado Git, el canal remoto y los bloqueos existentes.
No ejecuta el backup, las pruebas ni la sonda. El canal puede avanzar después.
Verifica una copia independiente y comprueba que la sonda elegida ya responde
correctamente en la versión anterior.

### Ejecución manual y aceptación

El [actualizador](../scripts/update_safe.sh) consulta /readyz por defecto.
Fija EDGE_EXPECTED_SHA al commit completo validado y usa --channel stable.
En instalaciones anteriores prepara primero una copia revisada del nuevo
actualizador junto a maintenance.sh y src/maintenance.py. El anterior no cambia
dependencias. Revisa las unidades locales antes de instalar cambios. Protege
backups con propietario root y modo 0700 y excluye la ruta de Gunicorn.
Conserva el entorno anterior y comprueba la restauración aislada antes de promover.

1. Toma el bloqueo compartido de mantenimiento y un `update.lock` exclusivo
   sin espera. Rechaza cambios locales, comprueba el avance de la rama local
   de destino respecto al remoto y exige herramientas de validación.
2. Usa el backup de la revisión anterior con el mismo descriptor compartido.
   Después extrae el candidato en un directorio temporal.
3. Ejecuta compilación, Ruff, mypy y pytest con la selección predeterminada.
   El límite predeterminado de 900 s se aplica a cada comando de validación.
   Si cambian los requisitos, prepara otro entorno, valida pip check y conserva el anterior como env.*.previous. Las unidades se revisan aparte.
4. Reinicia el servicio y prueba la URL hasta cinco veces con `curl --fail` y
   cinco segundos por intento. Comprueba el estado HTTP sin interpretar el JSON.
5. Tras la aceptación actualiza la rama y registra `previous_commit`, `commit`,
   canal y hora en `data/last_update.json`. Contrasta el registro con el checkout,
   el proceso, las sondas y el journal.

### Si falla la actualización

Tras instalar su manejador de errores, el script intenta restaurar el checkout
anterior y la rama. Si ya intentó reiniciar, vuelve a reiniciar y comprueba la
misma URL. Un fallo de la propia sonda también puede impedir validar la reversión.
Un corte de corriente puede evitar que se ejecute el manejador.

Mantén el acceso cerrado si el estado es incierto. Compara el SHA y la rama
con lo registrado antes de empezar. Verifica los datos, el entorno Python,
las unidades y las sondas por separado. El rollback cubre código y el cambio de entorno Python. Si hace falta
recuperar datos, selecciona explícitamente una copia y revisa qué filas perderías.

### Programación opcional

La [unidad de actualización](../systemd/edge-sec-agent-update.service) comprueba
`/etc/edge-sec-agent/update.enabled`. El disparo periódico requiere además el
temporizador activo. Para conservarlo tras reiniciar debe estar habilitado.
El script directo omite esa condición. El canal predeterminado es `stable`.
`main` y `master` requieren `EDGE_ALLOW_MAIN_UPDATE=1`.

Solo tras validar la ruta manual y aceptar la ejecución de código remoto como
root, configura `EDGE_UPDATE_CHANNEL` y, si procede, `EDGE_HEALTH_URL` en el
fichero de entorno de la unidad. Activa la programación con los siguientes comandos.

```bash
sudo mkdir -p /etc/edge-sec-agent
sudo touch /etc/edge-sec-agent/update.enabled
sudo systemctl enable --now edge-sec-agent-update.timer
```

Para suspender la programación usa `sudo systemctl disable --now edge-sec-agent-update.timer`.
Comprueba por separado la tarea en curso y la existencia del marcador de activación.

## Firewall (IPv4 + IPv6)

Antes de usar [las reglas](../scripts/apply_firewall.sh), comprueba la consola,
el acceso SSH de administración por Tailscale y el orden efectivo de ambas tablas.

```bash
sudo /opt/edge-sec-agent/app/current/scripts/apply_firewall.sh --dry-run
sudo iptables -S INPUT
sudo ip6tables -S INPUT
```

El script comprueba y añade reglas para loopback en 5000 y 11434, y para
`tailscale0` en 2222 y 2223. Añade descartes para el resto del tráfico hacia
esos puertos y para 22. Una regla anterior puede cambiar el resultado.
El acceso a Nginx en 8443 necesita una política propia.

La [unidad](../systemd/edge-firewall.service) se ordena tras Tailscale.
El script evita vaciar las cadenas. Evita restaurar tablas completas sobre
cadenas gestionadas por Tailscale. Revisa las coincidencias antes de utilizar
`--remove` y la persistencia de la unidad antes de reiniciar el equipo.

## Integración y promoción

El [workflow](../.github/workflows/ci.yml) responde a push y PR hacia `main`, `stable`
y `chore/reconcile-agent-prompts`, además de lanzamientos manuales.
Con Python 3.11 en Ubuntu x86_64 y ARM64 ejecuta Ruff, Gitleaks, mypy, pytest,
compilación y controles de scripts y unidades. La verificación de systemd usa
rutas sustituidas. La selección adicional de integración en ARM64 ejecuta
el CLI real con datos aislados.

Revisa el resultado del SHA concreto y compara los árboles antes de promover
`main` a `stable`. Un merge puede cambiar el SHA sin cambiar los archivos.
GitHub Actions no
instala la revisión en el nodo. Los canales, las etiquetas publicadas y el
commit en ejecución tienen ciclos distintos.

### Comprobaciones de 1.4.2

- ssh_logs_readable indica acceso directo a ficheros. ssh_source identifica el resumen
  del journal o los ficheros con fecha reconocida (15 minutos). Sin fuente fiable,
  un cero no demuestra ausencia de intentos.
- EDGE_TRUST_TAILSCALE_BINDS=1 excluye del cálculo los enlaces exclusivos a
  %tailscale0, incluso de otras aplicaciones. Dejar desactivado si no se confía
  en todos esos enlaces. Un enlace comodín al mismo puerto mantiene la penalización.
- El resumen Cowrie examina hasta 4 MiB recientes e indica truncated. Las alertas
  saltan registros completos mayores de 1 MiB. No ejecutar pruebas de entrega en producción.
- Aplicar los criterios del perfil elegido. Mantener desactivado `edge-sec-agent-update.timer`.

## Perfiles de funcionamiento

### Uso intermitente

Evalúa por separado cada intervalo encendido. Anota fuera de Git la hora UTC prevista del apagado, su confirmación, el identificador de arranque, la revisión y las primeras y últimas muestras. Si falta confirmación, registra el intervalo como de causa desconocida. Perder la conexión con el router por sí solo no demuestra un apagado.

1. Comprueba arranque automático, identidad y directorio del proceso, timers habilitados y sus resultados. Contrasta el diario con el tiempo monotónico. Un contador NRestarts a cero no excluye reinicios manuales ni cambios de arranque.
2. Verifica la hora sincronizada antes de interpretar periodos, podas o copias. Separa las filas anteriores al ajuste del reloj. El muestreo se programa a los tres minutos del arranque y cada quince minutos con una precisión configurada de 15 s. Investiga retrasos, huecos, duplicados o saltos de reloj con el diario de la unidad. Las consultas de informes pueden crear filas adicionales.
3. Exige sondas locales correctas, SQLite íntegro y ausencia de reinicios o fallos persistentes. Para cada hora de actividad comprueba el resultado de la copia y su contenido. Una sesión corta puede terminar antes de la primera copia. El timer persistente puede recuperar un disparo vencido, sin reconstruir todas las horas apagadas.
4. Si falla la red, compara las muestras locales con el momento de recuperación del enlace. Al volver, comprueba sincronización, acceso autenticado y ejecución posterior de los timers. Registra por separado una recuperación al arrancar y una reconexión en caliente.
5. Registra fallos transitorios y confirma el siguiente ciclo correcto. El resumen de autenticación caduca a los cinco minutos. Ante datos ausentes revisa `ssh_source`. El emisor Cowrie configura un timeout de diez segundos y puede reintentar en la siguiente ejecución. Comprueba el cursor para detectar retrasos o duplicados.

### Funcionamiento continuo

**Prueba de 24 horas consecutivas no realizada.** Es opcional para el uso intermitente y necesaria para acreditar el perfil continuo. Elige un periodo de al menos 86 400 segundos monotónicos con el mismo arranque, proceso y SHA. Un reinicio o cambio de revisión inicia otro periodo. No sumes sesiones. Conserva evidencias periódicas fuera de la placa para poder identificar interrupciones aunque el journal sea volátil.

Comprueba al inicio, periódicamente y al final los intervalos, errores, RAM, CPU, temperatura, tareas, espacio, latencia y sondas locales y remotas. Contrasta los incrementos de CPUUsageNSec con el tiempo transcurrido y observa MemoryCurrent, MemoryPeak y TasksCurrent. Investiga tendencias crecientes, procesos huérfanos y trabajos que excedan su intervalo. Los contadores HTTP son por worker. Un día correcto no garantiza disponibilidad futura.

### Comprobaciones comunes

```bash
date -u
cat /proc/sys/kernel/random/boot_id /proc/uptime
journalctl --list-boots
systemctl show edge-sec-agent -p MainPID -p ActiveEnterTimestampMonotonic -p NRestarts -p CPUUsageNSec -p MemoryCurrent -p MemoryPeak -p TasksCurrent
systemctl list-timers --all 'edge-sec-agent-*'
journalctl -b -u edge-sec-agent-sample -u edge-sec-agent-backup -o short-monotonic --no-pager
df -h /opt
```

Conserva el journal en privado. Comprueba SQLite bajo bloqueo compartido sin marcador de recuperación. No fuerces un checkpoint durante la observación.

El watchdog consulta `/livez`. Si Ollama está caído, `/v1/global/health` puede devolver 503 mientras `/readyz`, métricas y muestreo funcionan. La consulta de modelos tiene un timeout de 1,5 s y caché de 15 s por worker. Tras recuperar Ollama espera la renovación de la caché. No reinicies la API por una degradación aislada de la IA.

### MicroSD, crecimiento y cortes de alimentación

- Cada inserción elimina filas de más de 30 días según UTC. Eliminar filas no garantiza reducir el fichero físico. Vigila por separado la base, WAL, SHM y espacio libre. Investiga lectores prolongados si el WAL crece. Evita compactaciones periódicas sin necesidad.
- El muestreo JSON evita generar informes. Los informes manuales se acumulan y cada copia vuelve a comprimirlos. La rotación predeterminada de copias conserva al menos 14 días completos. Revisa los límites de journald y la rotación de los logs de cada servicio. El agente no impone una cuota conjunta.
- Si apagar el router corta la alimentación, completa antes el apagado ordenado de Linux. Para uso permanente considera alimentación respaldada y almacenamiento de alta resistencia. Vigila errores MMC, E/S, ext4 y montajes en solo lectura. Una advertencia de configuración al iniciar requiere seguimiento aunque el montaje posterior funcione.
- Tras una interrupción conserva el conjunto SQLite y su [WAL](https://sqlite.org/wal.html). No separes la base de las transacciones pendientes ni elimines el WAL manualmente. Verifica integridad y últimos registros antes de reanudar escrituras. La prueba de salida abrupta del proceso no reproduce la pérdida eléctrica del controlador de la tarjeta.
- Una copia interrumpida puede dejar un directorio `.pending.*`. Exclúyelo de la recuperación y verifica el último paquete completo fuera de la tarjeta. Un apagado durante la actualización puede impedir el rollback automático. Con alimentación estable, contrasta checkout, entorno Python, unidades y metadatos antes de arrancar. Si existe `.edge-restore`, sigue el [runbook](RECOVERY_RUNBOOK.md).

Ambos perfiles requieren un origen de código confiable, permisos verificados, copia externa restaurable y reversión ensayada. No detengas ni reinicies la unidad de firewall durante el cambio de árbol. Revisa antes su ExecStop y protege las rutas que pueda ejecutar.
