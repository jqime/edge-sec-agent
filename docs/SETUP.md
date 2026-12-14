# Instalación nativa en DietPi o Debian ARM64

La instalación se inicia desde una shell del operador. Requiere systemd en ejecución, Git, certificados de confianza, acceso al repositorio y a los repositorios de paquetes, al menos 450 000 KiB de RAM y 2 GiB de disco libre. La cuenta administrativa instala el servicio. Gunicorn funciona como `edgesec` y escucha en loopback.

## Elegir acceso y revisión

El firewall predeterminado requiere `tailscale0` y bloquea SSH por el puerto 22. Comprueba la sesión administrativa por la tailnet y conserva acceso por consola antes de activarlo. Para un agente local bajo una política de red gestionada aparte, añade `--without-firewall` tanto a la simulación como a la instalación. Esa opción omite la instalación del firewall en un nodo nuevo. Un firewall preexistente conserva su estado.

```bash
git clone --branch stable https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
git rev-parse HEAD
./scripts/bootstrap_debian_arm64.sh --channel stable --dry-run
```

Comprueba el SHA, la plataforma, el modo de firewall y el espacio disponible. La simulación se puede ejecutar sin root, también mediante `./install.sh --dry-run` desde el clon. Para instalar ejecuta explícitamente el mismo comando sin `--dry-run` como administrador.

```bash
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable
systemctl is-active edge-sec-agent edge-sec-agent-health.timer edge-sec-agent-backup.timer
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
```

Se pueden seleccionar ramas y etiquetas con `--channel`. Contrasta el SHA anunciado con el de la etiqueta, incluida su desreferencia si está anotada. Las etiquetas históricas contienen el instalador de su propia revisión. Repetir el instalador sobre el mismo SHA preserva la configuración existente. Si el canal ha avanzado, usa [la actualización y su rollback](OPERATIONS.md#actualización-automática-segura-opt-in).

## Configuración del operador

| Uso | Qué aportar |
|---|---|
| Agente local, SQLite e informes | Ningún token. El instalador crea `config/edge-sec-agent.env` con las rutas del nodo. Mantén juntos `EDGE_DATA_DIR`, `EDGE_DB_PATH` y la configuración de los participantes según el [runbook](RECOVERY_RUNBOOK.md). |
| HTTPS con Nginx nativo | Certificado, clave privada y archivo de Basic Auth indicados en [la configuración de referencia](../nginx_agent.conf). Comprueba configuración y autenticación antes de dar acceso remoto. |
| Proxy de demostración con Compose | Define `BASIC_AUTH_PASS` en la shell del operador mediante entrada oculta o un gestor de secretos. Compose lo entrega como secreto al proxy. El arranque del proxy exige un valor y aplica ese valor también a un volumen SSL existente. Revisa la publicación del puerto 9443 antes de usarlo en una red compartida. |
| Alertas de Cowrie | Si activas el notificador, facilita `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en un fichero privado legible por el usuario del servicio y configura `SECRETS_PATH`. Con credenciales ausentes el notificador termina con error antes de consumir eventos. |
| IA local | Configura Ollama y sus modelos únicamente si usas el [RAG](RAG.md). Sin Ollama el informe local sigue disponible y la salud global puede devolver 503. |

Mantén las credenciales fuera del checkout y de los argumentos de comandos. La simulación comprueba los requisitos del agente y del modo elegido. El aprovisionamiento de Tailscale, Nginx, Fail2Ban, Cowrie y Ollama es independiente.

## Retirar el servicio conservando el estado

Registra las unidades activas y guarda una copia verificada de SQLite e informes, junto con copias separadas de configuración y secretos. Durante la ventana de mantenimiento, deshabilita y detén los temporizadores del agente. Espera a que terminen los trabajos y detén el agente. Conserva `data/`, `reports/`, `backups/`, `config/`, los secretos y la cuenta propietaria. Si retiras las unidades instaladas, revisa sus rutas con `systemctl show -p FragmentPath` y recarga systemd después. Retirar `edge-firewall.service` afecta las reglas de acceso y requiere un plan de red aparte.
