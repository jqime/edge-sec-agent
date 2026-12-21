# Recuperación del agente en Debian o DietPi ARM64

Antes de operar como root verifica la [integridad del código](OPERATIONS.md#integridad-de-la-instalación). Usa copias de origen autenticado y destinos preparados con el propietario del servicio. No restaures desde rutas enlazadas. La restauración rechaza enlaces y entradas especiales en el archivo de informes.

Para recuperar datos en un host ya instalado, empieza en el
[paso 5](#5-restaurar-datos-persistentes). Los primeros cuatro pasos son una
guía de reconstrucción. Consulta el [alcance ensayado](ARCHITECTURE.md#evidencia-y-límites)
antes de planificar una ventana. Usa Bash y el layout estándar en los ejemplos.

## 1) Reinstalar SO y red base

1. Instalar Debian/DietPi ARM64.
2. Configurar red/SSH de forma manual y segura.
3. Validar acceso remoto (idealmente por Tailscale + puerto SSH alternativo).

## 2) Clonar repositorio

```bash
git clone --branch stable https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
```

## 3) Preparar la configuración fuera de Git

Custodia por separado la configuración, los secretos, las credenciales de TLS
y Basic Auth, y las claves de administración. La copia del agente cubre SQLite
e informes cuando existen. El índice RAG y los logs de Cowrie requieren su
propio procedimiento. Trabaja con el nodo aislado y la copia fuera de las
rutas activas y de retención.

## 4) Instalar el servicio base

Revisa la [configuración del operador](SETUP.md) y la
[política de ingreso](OPERATIONS.md#firewall-ipv4--ipv6) antes de instalar.
El ejemplo presupone una política de red independiente. Comprueba el SHA
anunciado frente al commit previsto y la compatibilidad con el esquema
guardado antes de aplicar el cambio.

```bash
./install.sh --channel stable --without-firewall --dry-run
```

```bash
sudo ./install.sh --channel stable --without-firewall
```

El instalador arranca la API y temporizadores. Mantén cerrado el acceso.
Con los servicios parados en el paso 5, contrasta la configuración nueva con
la guardada, recupera los ajustes y permisos necesarios y comprueba las rutas
antes de restaurar datos.

## 5) Restaurar datos persistentes

Identifica la fecha de la copia y qué escrituras posteriores sustituirá. Reserva espacio para la preparación y la reversión. Registra el estado inicial del agente y de cada temporizador con `systemctl is-active` e `is-enabled`. Los pasos siguientes corresponden al layout estándar. Si personalizaste rutas, confirma las mismas rutas efectivas de datos e informes en el servicio, backup y restaurador antes de continuar.

1. Abre la ventana de mantenimiento y detén la entrada de nuevas operaciones, incluidos clientes externos, tareas cron y productores manuales. Detén los temporizadores para evitar nuevas ejecuciones.

   ```bash
   sudo systemctl stop edge-sec-agent-health.timer edge-sec-agent-backup.timer edge-sec-agent-sample.timer edge-sec-agent-update.timer
   systemctl list-jobs --no-pager
   systemctl show edge-sec-agent-{health,backup,sample,update}.service -p Id -p ActiveState -p SubState -p Result
   ```

   Espera a que termine cualquier trabajo en curso. Repite ambas consultas hasta que las unidades instaladas estén inactivas y sin trabajos en cola. Investiga cualquier fallo antes de continuar. Interrumpir un actualizador en curso podría cortar su reversión.

2. Detén el agente. Mantén detenidos los clientes externos durante toda la ventana. Si necesitas preservar el estado actual, haz ahora una copia independiente y verifícala antes de sustituirlo.

   ```bash
   sudo systemctl stop edge-sec-agent.service
   systemctl show edge-sec-agent.service -p ActiveState -p SubState
   ```

3. Elige un directorio de procedencia conocida e inmutable. El manifiesto
   identifica hora y rutas. SHA-256 comprueba los archivos enumerados y carece
   de firma. Una copia sin base o sin informes puede tener checksums válidos.
   El siguiente control exige **ambos** componentes. Ejecútalo con acceso de
   lectura a la copia, solo sobre una instantánea cerrada y sin WAL pendiente.

   ```bash
   read -r -p 'Ruta absoluta de la copia seleccionada: ' backup_dir
   (
     set -eu
     [[ "$backup_dir" = /* ]] || { echo 'Se requiere una ruta absoluta' >&2; exit 1; }
     cd -- "$backup_dir"
     cat manifest.txt
     sha256sum -c SHA256SUMS
     for file in history.db reports.tar.gz manifest.txt; do
       if ! test -s "$file" || ! grep -Fqx "  $file" < <(cut -c65- SHA256SUMS); then
         echo "Componente vacío, ausente o sin checksum: $file" >&2
         exit 1
       fi
     done
     result=$(sqlite3 -readonly 'file:history.db?immutable=1' 'PRAGMA integrity_check;')
     [[ "$result" = ok ]] || { echo 'Falló integrity_check' >&2; exit 1; }
     sqlite3 -readonly 'file:history.db?immutable=1' 'SELECT count(*), max(id) FROM metrics;'
     tar -tzf reports.tar.gz
     echo 'Comprobaciones previas superadas'
   )
   ```

   Revisa el inventario, el periodo y las filas esperadas. Un archivo de
   informes vacío de contenido útil también puede superar el control.
   Si falta el mensaje de éxito o el contenido esperado, detente. Conserva
   la copia y el estado actual. No extraigas archivos de origen desconocido.

4. Solo después de validar la copia, en la misma shell, ejecuta el restaurador.

   ```bash
   sudo /opt/edge-sec-agent/app/current/scripts/restore_state.sh "$backup_dir"
   ```

   Si falla, mantén cerrados los accesos y sigue la
   [recuperación tras un fallo](#activación-y-recuperación-tras-un-fallo).
   Conserva siempre `.edge-maintenance.lock`.

## 6) Validar salud y servicios

Comprueba la ausencia del marcador `data/.edge-restore` y verifica los contenidos de SQLite e informes contra la copia elegida. Comprueba que `edgesec` puede leer y escribir en los destinos activos. Si se creó `history.db` como root y el servicio usa el propietario estándar, corrígelo con `sudo chown edgesec:edgesec /opt/edge-sec-agent/data/history.db`.

Antes de arrancar la API compara las filas completas y el contenido de los
informes. Ejemplo para la base estándar con permisos de lectura en ambos
destinos, desde la misma shell:

```bash
(
  set -eu
  cd -- "$backup_dir"
  python3 - <<'PY'
import sqlite3
from contextlib import closing
from itertools import zip_longest
from pathlib import Path

def rows(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise SystemExit("SQLite no supera integrity_check")
        yield from db.execute("SELECT * FROM metrics ORDER BY id")

expected = rows("history.db")
actual = rows("/opt/edge-sec-agent/data/history.db")
if any(a != b for a, b in zip_longest(expected, actual)):
    raise SystemExit("Las mediciones no coinciden")
PY
  tar --compare --gzip --file="$PWD/reports.tar.gz" --directory=/opt/edge-sec-agent/reports
  echo 'Mediciones e informes comprobados'
)
```

GNU tar también puede avisar de diferencias de metadatos. Investiga cada
diferencia antes de continuar. Este cotejo lee las mediciones por filas
y solo compara los informes enumerados. Revisa aparte los archivos extra.
Al arrancar se pueden podar mediciones de más de 30 días.

Si el agente estaba en servicio, arráncalo y verifica las sondas antes de admitir clientes.

```bash
sudo systemctl start edge-sec-agent.service
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' http://127.0.0.1:5000/v1/global/health
```

Un 503 global puede señalar un fallo de Ollama incluso con SQLite listo. Contrasta el diagnóstico con el estado anterior.

## 7) Volver a producción

Restablece únicamente los temporizadores, productores y accesos que estaban activos al abrir la ventana. Comprueba la próxima ejecución de los temporizadores de backup, muestreo y salud, y verifica el acceso habitual a través del proxy. Deja registrado el directorio de la copia restaurada, el resultado y cualquier incidencia.

## Activación y recuperación tras un fallo

Usa un backup de procedencia conocida, inmutable durante toda la operación.
Detén también productores de informes, clientes SQLite y tareas de backup o
actualización. Reserva espacio para ambas versiones de la base y del árbol de
informes. El directorio padre de los informes debe permitir renombrar el árbol completo.
Un punto de montaje en la propia ruta de informes puede impedir esa operación.

El restaurador comprueba `SHA256SUMS`, prepara una base validada y conserva una
copia lógica del destino mediante SQLite, incluidos datos confirmados en WAL.
Extrae los informes sobre una copia privada del árbol actual para conservar los
archivos ajenos al backup. Activa los informes mediante renombrados en su propio
sistema de archivos. Para una base existente se usa la API de backup de SQLite.
Si falta el destino, se publica la base preparada con un enlace duro en el
mismo sistema de archivos. Hay una ventana entre operaciones. Mantén los
servicios detenidos hasta verificar el resultado.

Ante un error ordinario de activación se intenta deshacer los renombrados. Si el proceso se
interrumpe o falla la compensación, conserva los servicios detenidos. El
directorio `$EDGE_DATA_DIR/.edge-restore` bloquea nuevos intentos (por defecto
`/opt/edge-sec-agent/data/.edge-restore`). Preserva ese directorio y el
`report_work` que indica `recovery.json` antes de intervenir:

1. Sin `recovery.json` completo, la activación no debería haber comenzado.
   Comprueba las rutas y los originales. Con `committed`, los componentes seleccionados ya
   se activaron. Verifica su contenido antes de completar la limpieza.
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

## Exclusión durante el mantenimiento

En el layout DietPi el archivo persistente es
`/opt/edge-sec-agent/data/.edge-maintenance.lock`. Todos los procesos de una
instalación deben compartir el mismo directorio de datos e inodo, también al
montar volúmenes o personalizar rutas. Configura `EDGE_DATA_DIR` explícitamente
para todos si usas rutas no estándar. Usa un directorio de confianza con
permiso de paso para los participantes y de creación para el propietario del
servicio. El archivo se crea una sola vez (0644) y se abre para lectura incluso
para el bloqueo exclusivo en Linux local. Conserva el archivo durante limpieza,
actualización y recuperación manual.

Participan las rutas de base de datos e informes del CLI, la API dependiente
de esos datos, el backup, el actualizador y las utilidades
[show_history](../mcp_tools/show_history), [custom-report](../mcp_tools/custom-report)
y [backup](../mcp_tools/backup). Comprueba las rutas resueltas desde cada
entorno. El bloqueo compartido deja concurrir a estos participantes entre sí.

El [restaurador](../scripts/restore_state.py) espera hasta cinco segundos
por el bloqueo exclusivo antes de comprobar la copia. Si el estado está ocupado, termina con error. Los accesos
compartidos comprueban el marcador después de adquirir el bloqueo y fallan
inmediatamente si hay contención. En un worker ya iniciado, `/readyz`, `/metrics`
y `/v1/global/health` devuelven 503 durante la exclusión. `/livez` y `/api/metrics`
pueden seguir respondiendo. La inicialización de la base al arrancar también requiere acceso compartido.
El actualizador conserva su bloqueo compartido y presta el mismo descriptor al
backup. Un marcador tras interrupción exige la recuperación offline descrita
arriba antes de reabrir el acceso.

Mantén detenidos los clientes externos, scripts antiguos y herramientas de
administración durante todo el mantenimiento. El bloqueo es cooperativo. Dos
restauraciones con diferentes directorios de datos tampoco deben compartir
un árbol de informes. La base independiente de RAG queda fuera del backup del
agente. Al restaurar SQLite se sustituye la base por la instantánea elegida.
Para conservar escrituras posteriores a esa instantánea guarda un backup previo.
