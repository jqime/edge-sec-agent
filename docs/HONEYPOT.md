# Cowrie como sensor SSH opcional

Cowrie registra sesiones en un servicio señuelo separado del SSH de administración.
El agente puede resumir el log, enviar avisos a Telegram o analizar eventos con
el [CLI experimental](RAG.md). Cada consumidor tiene configuración propia.
El instalador básico deja el aprovisionamiento de Cowrie a cargo del operador.

## Separación de servicios

La [unidad del sensor](../systemd/cowrie.service) usa la cuenta `cowrie` y
limita las escrituras a su directorio `var` mediante `ProtectSystem=strict`
y `ReadWritePaths`. La instalación de referencia usa `edgesec`
para Gunicorn y el notificador. Conserva directorios y credenciales independientes.
El servicio de administración usa 2222 y el señuelo 2223. Comprueba los puertos
y las [reglas efectivas en ambas familias IP](OPERATIONS.md#firewall-ipv4--ipv6).
Una escucha en todas las interfaces requiere revisar la política de ingreso.

En la instalación documentada en octubre de 2026 se usó el directorio
`/opt/cowrie/cowrie-git` con el entorno `/opt/cowrie/venv`. Los ajustes locales
de `etc/cowrie.cfg` habilitaban SSH y la salida JSON, con Telnet deshabilitado.
Para aquella versión el fichero `etc/userdb.txt` requería ASCII. Mantén las
credenciales del señuelo separadas de las cuentas del host.

## Datos y privacidad

La ruta predeterminada es `/opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json`,
con un objeto por línea. Configura `COWRIE_LOG` en cada consumidor y concede
solo la lectura necesaria. Los eventos pueden contener credenciales, IP y
comandos introducidos por terceros. Evita publicar el log o los mensajes.

`GET /api/honeypot/summary` devuelve recuentos e IP de origen. Comprueba
`available` incluso con HTTP 200. Para una demostración usa datos sintéticos.
Este ejemplo local imprime solo el número de eventos de cada tipo conocido.

```bash
python3 - <<'PY'
import os
import json
from collections import Counter

path = os.getenv("COWRIE_LOG", "/opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json")
kinds = {"cowrie.session.connect", "cowrie.login.failed",
         "cowrie.login.success", "cowrie.command.input"}
counts = Counter()
with open(path, encoding="utf-8", errors="replace") as log:
    for line in log:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and str(event.get("eventid")) in kinds:
            counts[event["eventid"]] += 1
print(dict(counts))
PY
```

## Notificaciones a Telegram

La unidad instalada usa `/opt/edge-sec-agent/secrets.env` y conserva el estado en
`/opt/edge-sec-agent/data`. Verifica ambas rutas como `edgesec` antes de migrar
el script a `app/current`. Los valores de la tabla describen el script independiente.

El [temporizador](../systemd/cowrie-alert.timer) dispara el
[servicio](../systemd/cowrie-alert.service) a los 90 segundos del arranque
y después cada minuto. El [script](../scripts/cowrie_alert.sh) usa `flock`
para evitar dos ejecuciones simultáneas. Configura explícitamente su entorno
mediante un ajuste local de la unidad. La unidad incluida no carga el fichero
de entorno de Gunicorn.

| Ajuste | Comportamiento |
|---|---|
| `SECRETS_PATH` | Por defecto `secrets.env` en el checkout. Apunta a un fichero privado externo de confianza. El script lo interpreta como código de shell. |
| `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` | Sin ambos valores el script termina con código 78 antes de consumir eventos. |
| `COWRIE_ALERT_STATE_DIR` | Por defecto `data/` dentro del checkout. Usa un directorio persistente donde `edgesec` pueda guardar posición de lectura, orígenes y bloqueo. |
| `COWRIE_ALERT_SUPPRESS` | Suprime avisos repetidos de una misma IP durante 300 segundos por defecto. |

Se reinicia la lectura si el archivo es más corto que el desplazamiento guardado.
La rotación a un archivo mayor puede pasar inadvertida. La posición se actualiza
antes del envío. Una tarea exitosa no garantiza la entrega del aviso.
Verifica la recepción con un evento de prueba autorizado.

Los avisos pueden enviar IP, usuario, identificador de sesión o comando a un
servicio externo. Revisa la privacidad de los argumentos de los procesos y
mantén desactivado `COWRIE_ALERT_DEBUG` para evitar registrar respuestas.

## Evidencia histórica

El 17 de octubre de 2026 se registraron conexiones, autenticaciones y comandos
desde tres orígenes controlados. La documentación de octubre también recoge
una escucha en 2223, pruebas de filtrado desde LAN y loopback, un aviso para
15 eventos y una respuesta `ok: true` de Telegram. El análisis de systemd anotó
una exposición de 7,9 para la unidad de Cowrie en aquel equipo.

Estos resultados pertenecen a aquella configuración. La respuesta posterior
del [resumen de la API](ARCHITECTURE.md#evidencia-y-límites) no acredita el
estado actual del sensor, el aislamiento de red ni la entrega de mensajes.
