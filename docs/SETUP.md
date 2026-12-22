# Instalación nativa en DietPi o Debian ARM64

La instalación se inicia desde una shell del operador. Requiere systemd en ejecución, Git, certificados de confianza, acceso al repositorio y a los repositorios de paquetes, al menos 450 000 KiB de RAM y 2 GiB de disco libre. La cuenta administrativa instala el servicio. Gunicorn funciona como `edgesec` y escucha en loopback.

## Dependencias

El [proyecto](../pyproject.toml) declara Python 3.10 o posterior. CI usa 3.11.
[Flask, Gunicorn y Werkzeug](../requirements.txt) tienen versiones directas
fijadas. El [bootstrap](../scripts/bootstrap_debian_arm64.sh) instala además
las [herramientas de desarrollo](../requirements-dev.txt) para validar las
actualizaciones en el nodo. Sus versiones mínimas y las dependencias transitivas
pueden dar instalaciones distintas con el mismo commit.

El instalador comprueba paquetes de Debian para Git, certificados, Python,
venv, pip, curl y sqlite3. El modo con firewall añade iproute2 e iptables.
Presupone las herramientas básicas de Debian, incluidos Bash, tar, gzip,
sha256sum y flock. Verifica los permisos de lectura de los logs y sensores
desde la cuenta del servicio. Una instalación correcta puede carecer de señales.

## Elegir acceso y revisión

Para la versión de desarrollo espera la promoción independiente. Usa un clon verificado en una ruta exclusiva de root. El ejemplo coincide con el [README](../README.md#install-on-arm64) para un
host con política de red propia. `--without-firewall` omite la instalación del
firewall y conserva cualquier política existente. Si prefieres las
[reglas incluidas](OPERATIONS.md#firewall-ipv4--ipv6), confirma antes el acceso
por `tailscale0` al SSH de administración, conserva una consola y omite la
opción en **ambos** comandos. Las reglas añaden un descarte para el puerto 22.

```bash
git clone --branch stable https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
git rev-parse HEAD
./install.sh --channel stable --without-firewall --dry-run
```

Compara el SHA remoto de la simulación con el checkout revisado. La simulación
desde un clon no requiere root. El canal se vuelve a resolver al aplicar el
cambio. El instalador comprueba el SHA de su nuevo clon antes de continuar.

```bash
sudo env EDGE_EXPECTED_SHA="$(git rev-parse HEAD)" ./install.sh --channel stable --without-firewall
systemctl is-active edge-sec-agent edge-sec-agent-health.timer edge-sec-agent-backup.timer edge-sec-agent-sample.timer
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
```

El instalador acepta ramas y etiquetas. Usa una revisión que incluya las
opciones documentadas. El actualizador espera una rama remota.
Para repetir la instalación el checkout debe estar limpio en el mismo SHA.
El instalador conserva la configuración y rechaza unidades locales diferentes.
Puede haber creado paquetes, cuentas o directorios antes de detectar un conflicto.

Las unidades de referencia están en [systemd/](../systemd/). Para instalaciones
antiguas con el repositorio en `/opt/edge-sec-agent`, el instalador rechaza el checkout heredado. Sigue la [migración desde fuentes verificadas](OPERATIONS.md#integridad-de-la-instalación). Para otro SHA sigue el [procedimiento de actualización](OPERATIONS.md#actualización-automática-segura-opt-in).

## Configuración del operador

| Uso | Qué aportar |
|---|---|
| Agente local, SQLite e informes | Ningún token. El instalador crea `config/edge-sec-agent.env` con las rutas del nodo. Mantén juntos `EDGE_DATA_DIR`, `EDGE_DB_PATH` y la configuración de los participantes según el [runbook](RECOVERY_RUNBOOK.md). |
| HTTPS con Nginx nativo | Certificado, clave privada y archivo de Basic Auth indicados en [la configuración de referencia](../nginx_agent.conf). Comprueba configuración y autenticación antes de dar acceso remoto. |
| Proxy de demostración con Compose | Define `BASIC_AUTH_PASS` en la shell del operador mediante entrada oculta o un gestor de secretos. Compose lo entrega como secreto al proxy. El arranque del proxy exige un valor y aplica ese valor también a un volumen SSL existente. Revisa la publicación del puerto 9443 antes de usarlo en una red compartida. |
| Alertas de Cowrie | Si activas el notificador, facilita `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en un fichero privado legible por el usuario del servicio y configura `SECRETS_PATH` en [la unidad del notificador](HONEYPOT.md). Con credenciales ausentes el notificador termina con error antes de consumir eventos. |
| IA local | El [CLI Cowrie](RAG.md) admite `ask --local`. La inferencia requiere Ollama y sus modelos. Sin Ollama el informe local sigue disponible y la salud global puede devolver 503. |

Mantén las credenciales fuera del checkout y de los argumentos de comandos. La simulación comprueba los requisitos del agente y del modo elegido. El aprovisionamiento de Tailscale, Nginx, Fail2Ban, Cowrie y Ollama es independiente.

## Retirar el servicio conservando el estado

Registra las unidades activas y guarda una copia verificada de SQLite e informes, junto con copias separadas de configuración y secretos. Durante la ventana de mantenimiento, deshabilita y detén los temporizadores del agente. Espera a que terminen los trabajos y detén el agente. Conserva `data/`, `reports/`, `backups/`, `config/`, los secretos y la cuenta propietaria. Si retiras las unidades instaladas, revisa sus rutas con `systemctl show -p FragmentPath` y recarga systemd después. Retirar `edge-firewall.service` afecta las reglas de acceso y requiere un plan de red aparte.
