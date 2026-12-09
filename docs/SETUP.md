# Instalación en Orange Pi Zero 3 con DietPi

El equipo de referencia tiene 4 GB de RAM y usa DietPi sobre Debian ARM64.
Necesitas acceso administrativo, Git, conectividad y 2 GB libres para el
bootstrap. El firewall necesita las herramientas IPv4/IPv6 de iptables y comprueba la presencia de `tailscale0` por defecto. Si administras el equipo por SSH, comprueba primero que tienes una
vía de acceso compatible con la [política de firewall](OPERATIONS.md#firewall-ipv4--ipv6).

## Instalar y comprobar el agente

```bash
git clone --branch stable https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable
```

El bootstrap crea el entorno virtual con Flask y Gunicorn, instala las unidades
systemd y arranca el agente y el firewall. Comprueba el servicio en la placa.

```bash
systemctl is-active edge-sec-agent
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
curl -sS http://127.0.0.1:5000/v1/global/health
```

Para que se ejecuten los backups y el watchdog en este arranque, comprueba los timers y, si están inactivos tras la primera instalación, ejecuta `sudo systemctl start edge-sec-agent-backup.timer edge-sec-agent-health.timer`.

La ruta de salud devuelve un estado degradado si Ollama está ausente. Puedes
seguir consultando las métricas y generando el informe de seguridad.

## Componentes adicionales

- Configura Nginx si vas a acceder a la API mediante HTTPS. El repositorio incluye [la configuración de referencia](../nginx_agent.conf).
- Sigue [la guía de Cowrie](HONEYPOT.md) si quieres activar el sensor.
- Instala Ollama como servicio local y sigue [la guía RAG](RAG.md) si quieres consultar los eventos de Cowrie en lenguaje natural. El RAG usa su propio entorno virtual.
- Consulta el [manual de operaciones](OPERATIONS.md) para revisar el canal desplegado, gestionar systemd y recuperar una copia.
