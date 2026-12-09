# Runbook de recuperación total (Orange Pi / Debian ARM64)

## 1) Reinstalar SO y red base

1. Instalar Debian/DietPi ARM64.
2. Configurar red/SSH de forma manual y segura.
3. Validar acceso remoto (idealmente por Tailscale + puerto SSH alternativo).

## 2) Clonar repositorio

```bash
git clone --branch stable https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
```

## 3) Restaurar configuración/secrets fuera de Git

- Restaurar `/opt/edge-sec-agent/config/edge-sec-agent.env` desde un backup seguro.
- Recuperar por separado `/opt/edge-sec-agent/secrets.env` y las credenciales de TLS y Basic Auth. La copia del agente cubre SQLite e informes.

## 4) Ejecutar bootstrap

```bash
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable
```

## 5) Restaurar datos persistentes

Identifica la fecha de la copia y qué escrituras posteriores sustituirá. Reserva espacio para la preparación y la reversión. Registra el estado inicial del agente y de cada temporizador con `systemctl is-active` e `is-enabled`. Los pasos siguientes corresponden al layout estándar. Si personalizaste rutas, confirma las mismas rutas efectivas de datos e informes en el servicio, backup y restaurador antes de continuar.

1. Abre la ventana de mantenimiento y detén la entrada de nuevas operaciones, incluidos clientes externos, tareas cron y productores manuales. Detén los temporizadores para evitar nuevas ejecuciones.

   ```bash
   sudo systemctl stop edge-sec-agent-health.timer edge-sec-agent-backup.timer edge-sec-agent-update.timer
   systemctl list-jobs --no-pager
   systemctl show edge-sec-agent-{health,backup,update}.service -p Id -p ActiveState -p SubState -p Result
   ```

   Espera a que termine cualquier trabajo en curso. Repite ambas consultas hasta que las tres unidades estén inactivas y sin trabajos en cola. Investiga cualquier fallo antes de continuar. Interrumpir un actualizador en curso podría cortar su reversión.

2. Detén el agente. Mantén detenidos los clientes externos durante toda la ventana. Si necesitas preservar el estado actual, haz ahora una copia independiente y verifícala antes de sustituirlo.

   ```bash
   sudo systemctl stop edge-sec-agent.service
   systemctl show edge-sec-agent.service -p ActiveState -p SubState
   ```

3. Selecciona una copia de procedencia conocida e inmutable. Comprueba que incluye los componentes esperados. Desde una shell con acceso al backup, contrasta su manifiesto, verifica los checksums y ejecuta el restaurador solo si la verificación termina correctamente.

   ```bash
   backup_dir=/opt/edge-sec-agent/backups/REEMPLAZAR_POR_EL_BACKUP
   (cd "$backup_dir" && sha256sum -c SHA256SUMS) &&
     sudo /opt/edge-sec-agent/app/current/scripts/restore_state.sh "$backup_dir"
   ```

   Ante error, mantén cerrada la ventana y sigue [la recuperación tras un fallo](#activación-y-recuperación-tras-un-fallo). Conserva el archivo permanente `.edge-maintenance.lock`. Un fallo con marcador pendiente requiere intervención antes de reabrir el acceso.

## 6) Validar salud y servicios

Comprueba la ausencia del marcador `data/.edge-restore` y verifica los contenidos de SQLite e informes contra la copia elegida. Comprueba que `edgesec` puede leer y escribir en los destinos activos. Si se creó `history.db` como root y el servicio usa el propietario estándar, corrígelo con `sudo chown edgesec:edgesec /opt/edge-sec-agent/data/history.db`.

Si el agente estaba en servicio, arráncalo y verifica las sondas antes de admitir clientes.

```bash
sudo systemctl start edge-sec-agent.service
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' http://127.0.0.1:5000/v1/global/health
```

Un 503 global puede señalar un fallo de Ollama incluso con SQLite listo. Contrasta el diagnóstico con el estado anterior.

## 7) Volver a producción

Restablece únicamente los temporizadores, productores y accesos que estaban activos al abrir la ventana. Comprueba la próxima ejecución de los temporizadores de backup y salud, y verifica el acceso habitual a través del proxy. Deja registrado el directorio de la copia restaurada, el resultado y cualquier incidencia.

## 8) Política de firewall

El bootstrap activa la unidad de firewall. Antes de ejecutarlo, revisa la
[política de ingreso](OPERATIONS.md#firewall-ipv4--ipv6) y confirma que puedes
administrar el equipo por la vía prevista o desde la consola local.

### Activación y recuperación tras un fallo

Usa un backup de procedencia conocida, inmutable durante toda la operación.
Detén también productores de informes, clientes SQLite y tareas de backup o
actualización. Reserva espacio para ambas versiones de la base y del árbol de
informes. El padre de informes debe permitir renombrar el directorio completo.

El restaurador comprueba SHA256SUMS, prepara una base validada y conserva una
copia lógica del destino mediante SQLite, incluidos datos confirmados en WAL.
Extrae los informes sobre una copia privada del árbol actual para conservar los
archivos ajenos al backup. Activa los informes mediante renombrados en su propio
sistema de archivos. La copia transaccional SQLite se confirma al final. Hay
una ventana entre operaciones; mantén los servicios detenidos hasta el éxito.

Un error ordinario de activación deshace los renombrados. Si el proceso se
interrumpe o falla la compensación, conserva los servicios detenidos. El
directorio `$EDGE_DATA_DIR/.edge-restore` bloquea nuevos intentos (por defecto
`/opt/edge-sec-agent/data/.edge-restore`). Preserva ese directorio y el
`report_work` que indica `recovery.json` antes de intervenir:

1. Sin `recovery.json` completo, la activación no debería haber comenzado.
   Comprueba las rutas y los originales. Con `committed`, ambos componentes ya
   se activaron; verifica su contenido antes de completar la limpieza.
2. Para volver atrás antes de `committed`, si existe `report_work/previous`,
   aparta el árbol activo si lo hay y renombra `previous` a la ruta de informes.
   Si `had_reports` es falso y el árbol nuevo está activo, apártalo.
3. Si `restore_database` y `had_database` son verdaderos, valida
   `previous.db` con `PRAGMA integrity_check` y restáurala al destino con
   la API de backup de SQLite. Si el destino no existía, aparta la base creada
   junto con sus archivos auxiliares una vez cerradas las conexiones.
4. Verifica los datos e informes, conserva la evidencia de recuperación fuera
   de las rutas activas y solo entonces retira el marcador de recuperación `.edge-restore` y reanuda los servicios autorizados. Conserva siempre el archivo `.edge-maintenance.lock`.

Este procedimiento cubre fallos de proceso bajo mantenimiento exclusivo. Un
corte eléctrico puede afectar la persistencia de los renombrados y marcadores;
conserva una copia independiente en otro medio para fallos de almacenamiento.

### Exclusión durante el mantenimiento

En el layout DietPi el archivo persistente es
`/opt/edge-sec-agent/data/.edge-maintenance.lock`. Todos los procesos de una
instalación deben compartir el mismo directorio de datos e inodo, también al
montar volúmenes o personalizar rutas. Configura `EDGE_DATA_DIR` explícitamente
para todos si usas rutas no estándar. Usa un directorio de confianza con
permiso de paso para los participantes y de creación para el propietario del
servicio. El archivo se crea una sola vez (0644) y se abre para lectura incluso
para el bloqueo exclusivo en Linux local. Conserva el archivo durante limpieza,
actualización y recuperación manual.

El restaurador espera hasta cinco segundos por el bloqueo exclusivo antes de
comprobar la copia. Si el estado está ocupado, termina con error. Los accesos
compartidos comprueban el marcador después de adquirir el bloqueo y fallan
inmediatamente si hay contención. Un worker ya iniciado devuelve 503 en las
rutas HTTP dependientes; el watchdog puede seguir consultando `/livez`. La
inicialización de la base al arrancar también requiere acceso compartido.
El actualizador conserva su bloqueo compartido y presta el mismo descriptor al
backup. Un marcador tras interrupción exige la recuperación offline descrita
arriba antes de reabrir el acceso.

Mantén detenidos los clientes externos, scripts antiguos y herramientas de
administración durante todo el mantenimiento. El bloqueo es cooperativo. Dos
restauraciones con diferentes directorios de datos tampoco deben compartir
un árbol de informes. La base independiente de RAG queda fuera del backup del
agente. Una restauración válida sustituye los datos por la instantánea elegida;
para conservar escrituras posteriores a esa instantánea guarda un backup previo.
