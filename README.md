# Edge Security Agent

[![Edge Agent CI on main](https://github.com/jqime/edge-sec-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jqime/edge-sec-agent/actions/workflows/ci.yml)

When an ARM64 node stops reporting, can you tell a stalled worker from an unavailable database? Can you recover the last sample without overwriting the original?

[Run the five-minute demo](docs/presentation_guide.md) on Linux with [four synthetic events](tests/cowrie.jsonl). The Spanish CLI reports the evidence behind each count.

```text
fallos: 2 (cowrie.login.failed) 192.0.2.4=2
accesos: 1 (cowrie.login.success) 198.51.100.7=1
Sin evidencia suficiente para responder.
```

Edge Security Agent monitors **one Linux host** and records its local history.
It collects SSH failure counts, listening TCP ports, CPU temperature and memory use.
A Python CLI records samples in SQLite. A Flask API exposes health checks and Prometheus metrics.

The reference installation uses an **Orange Pi Zero 3 with 4 GB of RAM** running
DietPi on ARM64. The systemd unit starts two Gunicorn workers. Local security reports use
rules and host data without calling a language model.

[Try it locally](#quick-start) · [Install on ARM64](#install-on-arm64) · [Recovery](#backup-and-recovery) · [Validation](#reference-deployment) · [MIT license](LICENSE)

## Architecture

```mermaid
flowchart TD
    Proxy["Optional Nginx"] -->|HTTP on loopback| API["Gunicorn + Flask"]
    Watch["Watchdog"] -->|GET /livez| API
    API -->|Report request| CLI["sec-agent CLI"]
    Timer["15-minute sampler"] -->|JSON mode| CLI
    CLI -->|Record sample| DB[("SQLite · WAL")]
    CLI -->|Save report| Reports["Text or HTML"]
    DB --> Backup["Hourly backup"]
    Reports --> Backup
    Cowrie["Untrusted decoy log"] --> Filter["Allowlisted fields"] --> Local["Local analysis CLI"]
    Local -->|Question only| Model["Optional loopback classifier"]
```

All agent components share one host and its storage. The API and CLI read Linux
logs, sockets and sensors. Remote HTTPS requests can go through Nginx.
Report requests run the CLI synchronously. A separate timer triggers backups.
[Architecture and data flow](docs/ARCHITECTURE.md) · [Plain-text diagram](docs/architecture.txt)

**Reading a dashboard and collecting history are separate operations.** Scraping
`/metrics` leaves the sample count unchanged. Running `scripts/sec-agent --security`
adds a row and saves a text report. The native installer enables a
[15-minute timer](systemd/edge-sec-agent-sample.timer) that records one row per
run without generating a report. Existing nodes need the [unit migration](docs/OPERATIONS.md#muestreo-y-migración-a-14). When inserting a sample the agent
prunes samples older than 30 days. Report files have a separate lifecycle.

## Quick start

On Linux, start in an empty directory. You need Git, Bash, curl and Python 3.10+
with `venv`. The example uses a temporary data directory and a loopback listener.
It reads signals from the host where you run it.

```bash
git clone --branch main https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
```

Run the following in the same terminal. The subshell keeps the demo paths local
to this session. The files remain in the printed directory after you press Ctrl+C.

```bash
(
  set -e
  demo=$(mktemp -d)
  echo "Demo files: $demo"
  export PATH="$PWD/venv/bin:$PATH"
  export EDGE_DATA_DIR="$demo/data" EDGE_DB_PATH="$demo/data/history.db"
  export REPORTS_DIR="$demo/reports" SECRETS_PATH="$demo/secrets.env"
  scripts/sec-agent --security --json
  scripts/sec-agent --html
  gunicorn --bind 127.0.0.1:5000 wsgi:app
)
```

Open the dashboard at `http://127.0.0.1:5000/` or check the API from a second terminal.

```bash
curl -fsS http://127.0.0.1:5000/livez
curl -fsS http://127.0.0.1:5000/readyz
curl -fsS http://127.0.0.1:5000/metrics | grep '^edge_sec_security_score '
```

A ready database returns `{"sqlite_ok":true,"status":"ready"}`. The JSON command
records one sample and prints it. The HTML command renders a report with available
daily averages over seven days without adding another measurement.

## Install on ARM64

Use [systemd/](systemd/) for active units and [scripts/health_check.sh](scripts/health_check.sh) for read-only probes. The [legacy directory](legacy/) preserves older deployments for reference. Its root-based unit and historical health script do not describe the current service.

The native installer targets Debian or DietPi with a running systemd, Git, trusted
CA certificates and access to Git and package repositories. It checks for at least
450,000 KiB of RAM and 2 GiB free on the target filesystem. These are installation
thresholds. Allow additional space for reports, backups and recovery copies.

The quick start tracks main. For production wait for a reviewed promotion. Use a fresh administrator-controlled clone of the promoted `stable` and preview the installation
from the repository root. This example assumes the host already has a network
policy and leaves firewall management to the operator.

```bash
git rev-parse HEAD
./install.sh --channel stable --without-firewall --dry-run
```

Compare the preview SHA with the revision you reviewed. The installer resolves the
remote channel again when you apply it. On a new node, run the following as an
administrator only when ready to create the account, install packages and start services.

```bash
sudo env EDGE_EXPECTED_SHA="$(git rev-parse HEAD)" ./install.sh --channel stable --without-firewall
systemctl is-active edge-sec-agent edge-sec-agent-health.timer edge-sec-agent-backup.timer edge-sec-agent-sample.timer
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
systemctl list-timers --all 'edge-sec-agent-*'
```

> [!WARNING]
> Omitting `--without-firewall` selects the bundled firewall. It requires
> `tailscale0` and adds a drop rule for SSH on port 22. Verify administrative
> access through the tailnet and retain console access before using that mode.

The core service requires no application token. The installer writes
`/opt/edge-sec-agent/config/edge-sec-agent.env` on first use and preserves
existing configuration. Repeating the installer requires a clean checkout at
the selected revision. [Setup and operator inputs](docs/SETUP.md)

## Operating profiles

| Profile | Acceptance evidence |
|---|---|
| Intermittent | Check each powered session separately. Verify automatic startup, time sync, samples, readable backups and health after connectivity returns. Record planned shutdowns and investigate unexplained gaps. |
| Continuous | Observe the same boot, service and revision for at least 24 hours. Track resources, storage, failed jobs and gaps. **Pending on hardware.** |

Shut Linux down before disconnecting power. Losing the router can interrupt remote access while sampling continues locally. Keep backups off the card and schedule maintenance only with reliable power. See [operating checks and power loss](docs/OPERATIONS.md#perfiles-de-funcionamiento).

## Health and observability

| Endpoint | What the response tells you |
|---|---|
| `GET /livez` | A worker answered. The watchdog checks every two minutes and attempts a restart on failure. |
| `GET /readyz` | Checks SQLite with a read-only `quick_check`. Each worker caches the result for up to 30 seconds. Maintenance can still return 503. |
| `GET /v1/global/health` | Also checks resource thresholds and Ollama. A node without Ollama can return 503 while SQLite is ready. |
| `GET /metrics` | Prometheus text with resource, storage, request, score and build metrics. HTTP counters and process uptime belong to the responding worker. |
| `GET /api/metrics` | Live JSON snapshot including SSH failures and listening ports. |

The score combines security signals and resource pressure. Check
`unexpected_tcp_ports` and `ssh_logs_readable` on `/api/metrics`. Loopback-only
listeners are excluded. Set `EDGE_EXPECTED_TCP_PORTS` to a comma-separated
list of reviewed services. A bind alone cannot establish remote reachability.
Check `ssh_source` before interpreting a zero count. The optional
[Dropbear collector](docs/OPERATIONS.md#resumen-de-autenticación-en-dietpi)
publishes aggregate counters without granting the API access to the journal.
`ssh_logs_readable` refers only to the fallback log files.

The [API reference](docs/api_spec.yaml) also covers the dashboard, Cowrie summary,
model listing and report requests. `GET /v1/models` advertises `sec-agent`.
`POST /ask` and `POST /v1/chat/completions` trigger the CLI and return one JSON
response. The question is accepted for compatibility and does not change the report. Request bodies are limited to 64 KiB. A regular report request writes a sample and a text file.
The separate [experimental RAG CLI](docs/RAG.md) handles natural-language
queries about Cowrie events.

## Access and optional components

- **Local service.** Gunicorn runs as `edgesec` on `127.0.0.1:5000`. Local callers
  can reach Flask directly. The optional [Nginx configuration](nginx_agent.conf)
  adds TLS, Basic Auth and per-IP rate limiting on port 8443.
- **Host administration.** The [firewall rules](scripts/apply_firewall.sh) target
  administrative SSH on 2222 and optional Cowrie on 2223 via Tailscale. The
  operator provisions SSH, tailnet membership, access policy and proxy credentials.
- **Optional telemetry.** Fail2Ban can supply ban counts. [Cowrie](docs/HONEYPOT.md)
  supplies decoy SSH events. Its alert dispatcher can send event details to Telegram.
  Keep logs, credentials and backups private.
- **Container demo.** [Compose](docker-compose.yml) uses a separate Nginx container
  and publishes host port 9443. The native systemd procedures below apply to the host installation.

## Backup and recovery

The [backup job](scripts/backup_state.sh) uses SQLite's backup API to capture
committed data, including transactions in the write-ahead log. It runs
`integrity_check` on the copy, then archives the reports if present. Pause
writers if you need both snapshots to represent the same instant.

Each backup includes a manifest and SHA-256 checksums. Check for the expected
files as well as valid checksums. A job can succeed even when a missing source directory leaves reports out of the backup.

The [restorer](scripts/restore_state.py) verifies checksums, stages the available
components and keeps temporary copies for rollback. Directory renames and SQLite
commits are separate operations. A persistent marker blocks cooperating clients
if activation is interrupted. Stop the service, pause timers and wait for active
jobs to finish. External clients can bypass the lock and must stay offline too.

Use the [recovery runbook](docs/RECOVERY_RUNBOOK.md) to verify contents and reopen
the service. Keep independent copies off the device, including configuration,
credentials and any optional RAG index. Restoring an old database replaces newer rows.

## Releases and updates

Development merges into `main`. A separate promotion moves reviewed changes to
`stable`. [GitHub Actions](.github/workflows/ci.yml) runs checks on x86_64 and ARM64.
Both branches run CI on push and pull request. CI does not deploy to devices.

The updater tests an isolated archive and probes SQLite readiness independently
of Ollama. Changed requirements trigger a separate virtual environment. On failure
the updater attempts to restore the previous checkout and Python environment. Review the [acceptance probe and timer settings](docs/OPERATIONS.md#actualización-automática-segura-opt-in)
before enabling unattended updates.

Version 1.5.0 requires a [trusted migration](docs/OPERATIONS.md#integridad-de-la-instalación) for older layouts. Never run privileged scripts from service-writable paths. The [v1.3.0 release](https://github.com/jqime/edge-sec-agent/releases/tag/v1.3.0)
predates the cooperative maintenance lock and staged restore. Match recovery
instructions to the installed commit.

## Reference deployment

These records describe specific tests and maintenance windows. Check the running node separately.

| Environment | Evidence |
|---|---|
| Orange Pi Zero 3 · 21 Dec 2026 · 1.4.2 | Snapshot at 21:21 UTC. 274 MiB used of 3919 MiB system memory, 32.1 °C CPU, no swap. These are host observations, not process peaks. |
| Debian 13 ARM64 under QEMU · 13 Dec 2026 | Installed `77d64a8` twice without the firewall. An injected HTTP 503 exercised rollback to `2a0c6bd`. Recovery tests used synthetic data. |
| Orange Pi Zero 3 · 14 Dec 2026 | The agent on DietPi moved from `2a0c6bd` to [`3b49d31`](https://github.com/jqime/edge-sec-agent/commit/3b49d31f6f4f2747bdaa8fda38c4880b81a867cc). Backup checks passed. Saved rows and reports matched after startup. Health and backup timers were active. Automatic updates were disabled. |
| Follow-up · 14 Dec 2026 | [Promotion #34](https://github.com/jqime/edge-sec-agent/pull/34) brought documentation and test changes to `a4dcb3e`. The PR records 95 passing tests in an isolated checkout on the board. |
| Local Linux x86_64 · 14 Dec 2026 | At `a4dcb3e`, a test restored three rows and two reports, compared their contents and started Gunicorn again. Readiness returned 200. Global health returned 503 with Ollama unavailable. |

The [validation record](docs/ARCHITECTURE.md#evidencia-y-límites) distinguishes
hardware observations, CI and isolated recovery exercises. Continuous 24-hour
availability, recovery after power loss and a full rebuild of the physical node
remain unverified.

## Development and testing

From a disposable Linux checkout with the virtual environment above, run both
pytest selections. The default configuration excludes integration tests.

```bash
venv/bin/python -m pip install -r requirements-dev.txt
venv/bin/python -m pytest -q tests/
venv/bin/python -m pytest -q tests/ -m integration
venv/bin/ruff check src/ tests/
venv/bin/python -m mypy src/ --ignore-missing-imports
```

CI uses Python 3.11 and runs the integration selection on ARM64. For failure
handling, start with the [maintenance tests](tests/test_maintenance.py),
[backup and update tests](tests/test_ops_scripts.py) and
[concurrent startup regression](tests/test_database_startup.py).

## Further reading

The operator guides are in Spanish.

[Operations](docs/OPERATIONS.md) · [Demo guide](docs/presentation_guide.md) · [Roadmap](docs/ROADMAP.md) · [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md)
