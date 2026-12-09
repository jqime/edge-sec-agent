# Cowrie SSH Honeypot

Honeypot SSH aislado que captura intentos de acceso, credenciales y comandos de atacantes, y notifica por Telegram. El [RAG local](RAG.md) permite consultar los eventos bajo demanda.

## Instalación de referencia

- Servicio: `cowrie.service` (systemd) — `active`, `enabled`.
- Escucha: `0.0.0.0:2223` (puerto dedicado; **no** toca `2222` Dropbear ni `5000` API). Acceso entrante restringido por firewall a la interfaz `tailscale0` (ver *Aislamiento*).
- Usuario: `cowrie` (uid 993, cuenta bloqueada, sin privilegios).
- Directorio: `/opt/cowrie/cowrie-git` (checkout) + `/opt/cowrie/venv` (entorno Python).
- Versión Cowrie: `0.1.dev1+gc7773f497` · Twisted 26.4.0 · Python 3.13.5.
- Alertas: `cowrie-alert.timer` → `cowrie-alert.service` (cada 60 s) ejecuta `scripts/cowrie_alert.sh`.
- Endurecimiento systemd: `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict`, `ProtectHome=true`, `ProtectKernelTunables`, `ProtectControlGroups`, `RestrictRealtime`, `ReadWritePaths=/opt/cowrie/cowrie-git/var`.

## Aislamiento (principio de mínimo privilegio)

```
Atacante ──▶ :2223 ──▶ cowrie.service (User=cowrie, sin root)
                         │
                         └─▶ /opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json
                                      │
                          scripts/cowrie_alert.sh (User=edgesec)
                                      │
                                      └─▶ Telegram (TELEGRAM_BOT_TOKEN / CHAT_ID)

Producción (intacta): Dropbear :2222 (tailscale0) · Gunicorn :5000 (loopback) · Nginx :8443
```

Cowrie **no** comparte usuario, directorio ni puerto con el agente principal. El puerto `2223` está restringido por firewall (unit `edge-firewall`, `scripts/apply_firewall.sh`): solo se acepta tráfico entrante por la interfaz `tailscale0`; en cualquier otra interfaz (loopback, LAN, WAN) se descarta. Reglas espejo IPv4 + IPv6:

```
-A INPUT -i tailscale0 -p tcp --dport 2223 -j ACCEPT
-A INPUT -p tcp --dport 2223 -j DROP
```

Así, aunque el listener siga siendo `0.0.0.0:2223`, el honeypot solo es alcanzable desde la tailnet. Si la Pi se conecta a una red wifi pública, el puerto no queda visible para el resto de esa red.

## Configuración

Fichero: `/opt/cowrie/cowrie-git/etc/cowrie.cfg` (override de operador, generado con `cowrie init`).

| Ajuste | Valor | Nota |
|---|---|---|
| `[ssh] listen_endpoints` | `tcp:2223:interface=0.0.0.0` | Cambiado desde el default 2222 |
| `[ssh] enabled` | `true` | |
| `[telnet] enabled` | `false` | Sin conflicto de puerto |
| `[output_jsonlog] enabled` | `true` | Log JSON |
| `[output_jsonlog] logfile` | `${honeypot:log_path}/cowrie.json` | → `var/log/cowrie/cowrie.json` |
| `hostname` | `svr04` | Señuelo |

### Credenciales falsas (`etc/userdb.txt`)

```
root:x:123456
root:x:password
root:x:toor
admin:x:admin
admin:x:123456
user:x:user
```

Formato Cowrie `usuario:x:password` (el campo `x` se ignora). Estas credenciales **no** existen en el sistema real; solo permiten que Cowrie conceda una shell falsa y registre `cowrie.command.input`.

> **Importante:** `userdb.txt` se lee con encoding **ASCII** (`cowrie/core/auth.py`). Cualquier carácter no-ASCII (p. ej. un guion largo `—`) provoca un `UnicodeDecodeError` y rompe toda la autenticación. Mantener el fichero en ASCII puro.

## Logs

- Ruta: `/opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json` (una línea JSON por evento).
- Eventos relevantes: `cowrie.session.connect`, `cowrie.login.failed`, `cowrie.login.success`, `cowrie.command.input`.

Leer los últimos eventos:

```bash
tail -n 5 /opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json | python3 -m json.tool --json-lines
```

Resumen por tipo de evento:

```bash
python3 - <<'PY'
import json, collections
c = collections.Counter()
for line in open('/opt/cowrie/cowrie-git/var/log/cowrie/cowrie.json'):
    line = line.strip()
    if line:
        try:
            c[json.loads(line).get('eventid')] += 1
        except ValueError:
            pass
print(dict(c))
PY
```

## Alertas (`scripts/cowrie_alert.sh`)

- Ejecuta como `edgesec`; lee secretos de `SECRETS_PATH` o `<repo>/secrets.env` (fuera de Git, modo 600).
- Guarda el offset de lectura en `data/cowrie_alert.state` (solo procesa eventos nuevos; reinicia a 0 si el log rota).
- Anti-spam: `data/cowrie_alert.seen` suprime repetidos por IP dentro de `COWRIE_ALERT_SUPPRESS` segundos (por defecto 300).
- Lock con `flock` para evitar ejecuciones concurrentes.
- Variables: `COWRIE_LOG`, `COWRIE_ALERT_STATE_DIR`, `COWRIE_ALERT_SUPPRESS`, `SECRETS_PATH`, `COWRIE_ALERT_DEBUG=1` (imprime la respuesta de Telegram).

Comprueba el script que ejecuta la unidad instalada con `systemctl show cowrie-alert.service -p ExecStart -p User`. En el layout canónico configura `SECRETS_PATH` y `COWRIE_ALERT_STATE_DIR` para usar los destinos persistentes de esa instalación. Una ejecución manual puede enviar notificaciones reales.

## Verificación registrada en octubre de 2026

| Comprobación | Evidencia |
|---|---|
| Servicio activo | `systemctl is-active cowrie` → `active` |
| Escucha en 2223 | `ss -tlnp` → `0.0.0.0:2223` (twistd) |
| Acceso a 2223 | `iptables -S INPUT \| grep 2223` → `ACCEPT` en `tailscale0` + `DROP`; conexión desde loopback y desde la LAN → timeout (bloqueado) |
| Captura de intento | `cowrie.login.failed` en `cowrie.json` |
| Captura de comando | `cowrie.login.success` + `cowrie.command.input` |
| Anti-spam | 15 eventos → 1 alerta; eventos nuevos mismos IP → suprimidos |
| Telegram | Telegram devolvió `ok: true` a la solicitud de prueba |
| Timer automático | `cowrie-alert.timer` active/enabled; oneshot `status=0/SUCCESS`; próxima ejecución programada |
| Tras endurecimiento | login falso + `cowrie.command.input` siguen capturándose; `systemd-analyze verify` exit 0 |
| Exposición systemd | `systemd-analyze security cowrie.service` → 7.9 EXPOSED (honeypot emula sistema completo) |

## Evidencia de captura en entorno controlado

El 17 de octubre de 2026 se registraron eventos de conexión, autenticación,
ejecución de comandos en la sesión simulada y cierre. Los tres orígenes eran
locales o de la tailnet. La prueba documentó el funcionamiento del sensor
dentro de ese entorno. El resumen agregado se consulta mediante
`GET /api/honeypot/summary`. Los registros completos pueden contener datos
sensibles y deben permanecer en el equipo.

## Limitaciones y próximos pasos

- El resumen HTTP agrega eventos e IP de origen. El envío del temporizador y la recepción de un mensaje en Telegram se comprueban por separado.
- **Exposición systemd 7.9**: podría bajarse con `RestrictAddressFamilies`, `SystemCallFilter` o `MemoryDenyWriteExecute`, con riesgo de romper Cowrie; pendiente de validación por etapas.
- **Acceso al puerto**: `2223` está restringido a `tailscale0` por `edge-firewall` (aplicado y validado). Solo peers de la tailnet pueden alcanzar el honeypot.
- **Bloat/espacio**: el checkout + venv ocupan espacio en `/opt`; sin swap activo (decisión del owner).
