# Instalación en Orange Pi Zero 3 con DietPi

El equipo de referencia tiene 4 GB de RAM y usa DietPi sobre Debian ARM64.
Necesitas acceso administrativo, Git, conectividad y 2 GB libres para el
bootstrap. Si administras el equipo por SSH, comprueba primero que tienes una
vía de acceso compatible con la [política de firewall](OPERATIONS.md#firewall-ipv4--ipv6).

## Instalar y comprobar el agente

```bash
git clone https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable
```

El bootstrap crea el entorno virtual con Flask y Gunicorn, instala las unidades
systemd y arranca el agente y el firewall. Comprueba el servicio en la placa.

```bash
systemctl is-active edge-sec-agent
curl -sS http://127.0.0.1:5000/api/metrics
curl -sS http://127.0.0.1:5000/v1/global/health
```

La ruta de salud devuelve un estado degradado si Ollama está ausente. Puedes
seguir consultando las métricas y generando el informe de seguridad.

## Componentes adicionales

- Configura Nginx si vas a acceder a la API mediante HTTPS. El repositorio incluye [la configuración de referencia](../nginx_agent.conf).
- Sigue [la guía de Cowrie](HONEYPOT.md) si quieres activar el sensor.
- Instala Ollama como servicio local y sigue [la guía RAG](RAG.md) si quieres consultar los eventos de Cowrie en lenguaje natural. El RAG usa su propio entorno virtual.
- Consulta el [manual de operaciones](OPERATIONS.md) para revisar el canal desplegado, gestionar systemd y recuperar una copia.
