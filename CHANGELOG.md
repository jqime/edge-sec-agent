# Changelog

All notable changes to this project will be documented in this file.

## [1.5.0] - 2026-12-22

- Guard privileged jobs from outside the checkout. Require administrator-owned code and private state. Legacy installs require offline migration.
- Bound report requests to 64 KiB, run the container unprivileged and publish Compose on loopback.
- Classify Cowrie questions separately from exact counts. Preserve old indexes offline and ingest into a new version 2 database.
- Move the obsolete root unit and health script to legacy. Probe liveness and readiness without recording a sample.
- Add a synthetic demo and verification record.
- Separate intermittent operation from the pending 24-hour continuous test. Check WAL recovery after abrupt writer exit in isolation.

## [1.4.2]

- Stage dependencies, test the candidate before switching and probe readiness.
- Snapshot live WAL databases, verify retention candidates and isolate backups.
- Return 502/504 for report failures and avoid argument and filename collisions.
- Bound Cowrie summaries and release RAG writes during inference.
- Use a 15-minute SSH window and allow explicit trust of Tailscale interface bindings.

## [1.4.1]

- Add optional, time-limited aggregate Dropbear metrics and expose the SSH data source.
- Report current bans and distinguish unavailable Fail2Ban data with JSON null and Prometheus NaN.
- Retry rejected Cowrie notifications, detect rotated files and preserve partial lines.
- Exercise offline restore with synthetic reports, SQLite and real Gunicorn workers.

## [1.4.0]

- Record samples every 15 minutes on native installs without writing reports.
- Exclude loopback-only listeners from scoring and expose unexpected ports and SSH log availability.
- Preserve Cowrie alert state outside the checkout and append new events to compatible vector indexes.
- Include a separate Dropbear jail template, staged recovery and cooperative maintenance locking.
- Existing nodes require [unit migration](docs/OPERATIONS.md#muestreo-y-migración-a-14). See the [recovery runbook](docs/RECOVERY_RUNBOOK.md) before restoring data.

## [1.3.0] - 2026-12-05

- Add SQLite readiness independent of Ollama and storage metrics.
- Verify SQLite backup integrity, preserve WAL data, and roll back failed updates.
- Record the previous commit after a successful update and test failure paths.
- Document local startup, recovery verification, and vulnerability reporting.

## [1.2.0] - 2026-11-20

### Added
- Single-command ARM64 bootstrap entry point (`install.sh`) for the stable channel.
- Honeypot summary endpoint (`/api/honeypot/summary`) with aggregated event counts and source IPs.
- Live security score calculation for health and Prometheus endpoints.
- Deployment metadata persisted in `data/last_update.json`.
- Compatibility paths for legacy installations under `/opt/edge-sec-agent`.
- Professional project README describing architecture, deployment, operations and limitations.

### Changed
- Production systemd units use `/opt/edge-sec-agent/app/current` and `/opt/edge-sec-agent/app/venv`.
- Backup, health, firewall and Cowrie units use canonical deployment paths.
- Safe updater uses the installed application virtual environment.
- Git operations accept the service-owned checkout without global `safe.directory` changes.
- CI uses `actions/checkout@v4`, `actions/setup-python@v5` and explicit read-only permissions.

### Fixed
- Systemd validation now substitutes Cowrie and firewall executable paths.
- OpenAPI model and honeypot schemas are structurally consistent.
- Legacy production layouts are preserved during bootstrap instead of being replaced.
- Prometheus no longer reports stale or null security score values when SQLite has no recent metric.

### Validated
- CI passed on `ubuntu-latest` and `ubuntu-24.04-arm`.
- Orange Pi Zero 3 deployment reports `HEALTHY`.
- Ollama, SQLite, Cowrie, Nginx, Fail2Ban, Tailscale and the edge timers are active.

## [1.1.0] - 2026-10-17

### Security
- Rotados token de Telegram y password de Basic Auth (expuestos en el histórico).
- Eliminado el literal `REDACTED` de `tests/live_demo_trigger.ps1`.
- Firewall persistente IPv4 + IPv6 (unit `edge-firewall` idempotente).
- `SECRETS_PATH` y `REPORTS_DIR` derivados de `__file__` (systemd-safe).

### Fixed
- `/v1/chat/completions` y `/ask`: usan la variable real `_SECURE_AGENT_SCRIPT` en lugar del literal. Test cómplice reescrito.
- `source secrets.env` ya no aborta bajo `set -euo pipefail` (hash `$apr1$`).
- `sec-chat`: path corregido a `mcp_tools/` real.
- `check_cpu`: lógica de alerta corregida.

### Changed
- `stable` fast-forward a `main`. Tag `v1.1.0`.
- Timers `edge-sec-agent-health` y `edge-sec-agent-backup` activos; `update.timer` OFF (opt-in).
- Staging retirado.
- Legacy (14 ficheros) movido a `legacy/`.
- README con sección "Estado actual (TL;DR honesto)".

### Removed
- `app/` (shim PR#4 roto).
- Worktree `/root/edge-sec-agent-pr4`.
- Cruft `.bak` en `/etc/systemd/system/`.

## [1.0.0] - 2026-05-17

### Added
- Core security agent with Flask REST API (`src/agent.py`, `src/sec_web.py`)
- SQLite persistence with automatic 30-day data retention (`src/database.py`)
- Nginx reverse proxy with TLS 1.2/1.3, Basic Auth, Rate Limiting, and Security Headers (`nginx_agent.conf`)
- Gunicorn WSGI production server with systemd persistence (`edge-sec-agent.service`, `wsgi.py`)
- Fail2Ban integration with `dropbear` and `nginx-http-auth` jails
- MCP diagnostic tools: `check_disk`, `check_cpu`, `check_ram`, `check_fail2ban`, `check_connections`, `check_updates`, `check_processes`, `show_history`, `log-analyzer`
- Automated 7-step deployment script (`scripts/remote_deploy.sh`)
- Perimeter security audit script with 5 verification checks (`scripts/security_audit.sh`)
- PowerShell 5.1 live demo trigger for brute force simulation (`tests/live_demo_trigger.ps1`)
- Tribunal presentation guide (`docs/presentation_guide.md`)
- SSH hardening: port migration to 2222, iptables DROP on port 22 (IPv4 + IPv6)
- Prometheus-compatible `/metrics` endpoint
- Structured `/v1/global/health` health check endpoint

### Security
- Firewall: iptables DROP rule on port 22 (persistent)
- TLS: Self-signed 2048-bit certificate, 365-day validity
- Rate Limiting: 5 req/s per IP with burst of 10
- Basic Auth: HTTP authentication on all Nginx endpoints
- Security Headers: HSTS, X-Frame-Options, X-Content-Type-Options, X-XSS-Protection, Referrer-Policy
- Backend isolation: Gunicorn bound to 127.0.0.1:5000 only

### Optimizations
- DietPi-Ramlog integration for in-memory log processing
- SQLite write amplification mitigation via `prune_old_metrics()`
- Fail2Ban `backend = auto` for RAM-based log monitoring
