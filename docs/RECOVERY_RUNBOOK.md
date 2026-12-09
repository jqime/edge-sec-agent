# Runbook de recuperación total (Orange Pi / Debian ARM64)

## 1) Reinstalar SO y red base

1. Instalar Debian/DietPi ARM64.
2. Configurar red/SSH de forma manual y segura.
3. Validar acceso remoto (idealmente por Tailscale + puerto SSH alternativo).

## 2) Clonar repositorio

```bash
git clone https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
```

## 3) Restaurar configuración/secrets fuera de Git

- Restaurar `/opt/edge-sec-agent/config/edge-sec-agent.env` desde un backup seguro.
- Restaurar credenciales TLS/Basic Auth fuera del repositorio.

## 4) Ejecutar bootstrap

```bash
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable
```

## 5) Restaurar datos persistentes

En el layout estándar, selecciona el directorio real del backup y detén el
watchdog y el agente antes de copiar los archivos. Si la actualización
automática está activa, detenla durante la restauración.

```bash
backup_dir=/opt/edge-sec-agent/backups/REEMPLAZAR_POR_EL_BACKUP
sudo systemctl stop edge-sec-agent-health.timer edge-sec-agent-health.service
sudo systemctl stop edge-sec-agent
sudo /opt/edge-sec-agent/app/current/scripts/restore_state.sh "$backup_dir"
sudo chown edgesec:edgesec /opt/edge-sec-agent/data/history.db
sudo systemctl start edge-sec-agent edge-sec-agent-health.timer
```

El comando `chown` corresponde a los backups que incluyen la base de datos.
Ejecuta cada paso después de comprobar que el anterior terminó correctamente.

## 6) Validar salud y servicios

```bash
systemctl --failed --no-pager
systemctl status edge-sec-agent edge-sec-agent-backup.timer edge-sec-agent-health.timer --no-pager
curl --fail --silent http://127.0.0.1:5000/v1/global/health
curl --fail --silent http://127.0.0.1:5000/metrics
```

## 7) Volver a producción

1. Verificar reverse proxy + TLS + Basic Auth en Nginx.
2. Verificar que backend y Ollama no estén expuestos públicamente.
3. Habilitar update timer solo si está validado (`/etc/edge-sec-agent/update.enabled`).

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
   de las rutas activas y solo entonces retira el bloqueo y reanuda servicios.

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
