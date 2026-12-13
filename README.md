# Edge Security Agent

[![CI](https://github.com/jqime/edge-sec-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jqime/edge-sec-agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/jqime/edge-sec-agent)](https://github.com/jqime/edge-sec-agent/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Edge Security Agent monitors a single Linux node. It records security measurements
in SQLite, generates local reports and exposes health and Prometheus metrics.
The reference installation is an Orange Pi Zero 3 with 4 GB of RAM running
DietPi on Debian ARM64. The core report runs without a language model.

## What runs on the node

| Component | Operator-facing behavior |
|---|---|
| Agent and CLI | Collect SSH failures, listening ports, temperature and memory use. Run `scripts/sec-agent --security --json` to generate a report and record a measurement. SQLite uses WAL and prunes old metrics at initialization (30-day retention). |
| HTTP service | Gunicorn runs Flask as `edgesec` on `127.0.0.1:5000`. The reference Nginx configuration supplies TLS, Basic Auth and per-IP rate limiting on port `8443`. Install and configure Nginx separately. |
| Administration and firewall | The supplied IPv4/IPv6 rules permit administrative SSH on `2222` and optional Cowrie on `2223` through the Tailscale interface, and restrict backend ports to loopback. Review the effective rule order and the host's network configuration. |
| Maintenance | systemd units provide a two-minute watchdog, hourly backup and opt-in updates from `stable`. Backups cover the agent's database and reports when present. |
| Optional integrations | Fail2Ban supplies ban counts. Cowrie supplies honeypot events and can send Telegram alerts. Ollama powers the separate Cowrie RAG CLI. Configure these services separately. |

## Reference deployment

On **9 December 2026**, a read-only check on the Orange Pi found the deployed
checkout at [`2a0c6bd`](https://github.com/jqime/edge-sec-agent/commit/2a0c6bdc54a32b720ae6cd7c7c58b5320e37df4e),
then the tip of `stable`. The table records the evidence for that revision.

| Area | Observed result |
|---|---|
| Service | `/livez`, `/readyz`, global health and metrics returned HTTP 200. Global health reported `HEALTHY`. The backup and health timers were active. The automatic update timer was disabled. |
| Recovery | The latest backup passed SHA-256 verification, SQLite integrity checking and a gzip check of the reports archive. Both `root` and `edgesec` acquired a shared lock on the same filesystem device and inode. |
| Optional services | Cowrie's summary and Ollama's tags endpoint responded. The RAG index existed. Telegram delivery and a complete RAG query were outside this check. |
| Software tests | All 87 tests, including integration, passed locally on the deployed revision. The corresponding `main` tree passed [CI on x86_64 and ARM64](https://github.com/jqime/edge-sec-agent/actions/runs/48305085113). |

Availability over 24 continuous hours and recovery after power loss remain
unverified. The read-only hardware check did not exercise a production restore.
The [recovery runbook](docs/RECOVERY_RUNBOOK.md) describes the maintenance window
and the state to preserve after an interrupted restore.

## Quick start

Use a Debian/DietPi ARM64 host with Git, administrative access, at least
450,000 KiB of total RAM and 2 GiB free under the installation root.
The bootstrap starts a firewall that expects `tailscale0` by default and adds a
drop rule for SSH on port 22. Before installing remotely, verify administrative
SSH over the intended tailnet path and retain console access for recovery.

```bash
git clone --branch stable https://github.com/jqime/edge-sec-agent.git
cd edge-sec-agent
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable --dry-run
```

Run the preview from the checkout. It checks the platform, memory, available space,
systemd, firewall prerequisite and requested Git ref before writing to the target.
For a loopback-only installation on a host with its own network policy, pass
`--without-firewall` to **both** commands. The core agent requires no application secrets.
See the [DietPi setup guide](docs/SETUP.md) for the operator inputs.

```bash
sudo ./scripts/bootstrap_debian_arm64.sh --channel stable
systemctl is-active edge-sec-agent edge-firewall
curl -fsS --max-time 5 http://127.0.0.1:5000/livez
curl -fsS --max-time 10 http://127.0.0.1:5000/readyz
systemctl list-timers --all 'edge-sec-agent-*'
```

The bootstrap starts and enables the health and backup timers. Automatic
updates have a separate opt-in. Repeat the bootstrap for the same revision.
Use the updater to move an existing installation to another revision. See
[Operations](docs/OPERATIONS.md).

## API surface

| Route | Purpose |
|---|---|
| `GET /` | Operator dashboard. |
| `GET /livez` | HTTP process liveness. The watchdog uses this probe. |
| `GET /readyz` | SQLite readiness. A running worker returns 503 during restore or pending recovery. |
| `GET /v1/global/health` | Hardware and dependency health. An unavailable Ollama can yield 503 while SQLite and the local report still work. |
| `GET /metrics` and `GET /api/metrics` | Prometheus exposition and a JSON security snapshot. The security score and Fail2Ban count are cached for five seconds per worker on health and Prometheus requests. |
| `GET /v1/models` | Advertises the report service identifier `sec-agent`. |
| `POST /v1/chat/completions` and `POST /ask` | Run the security report and return one JSON response. Natural-language analysis of Cowrie events is available through the separate RAG CLI. |
| `GET /api/honeypot/summary` | Aggregate event counts and source IPs. Credentials and captured commands stay out of this response. |

Basic Auth is enforced by the reference Nginx proxy. Direct loopback requests
reach Flask without that layer. See the [API contract](docs/api_spec.yaml).

## Operations

The standard layout keeps the checkout in `/opt/edge-sec-agent/app/current`, the
Python environment in `app/venv` and persistent `data/`, `reports/`, `backups/`
and `config/` outside the checkout. The separately provisioned `secrets.env`
also stays outside Git.

- **Back up.** Run `sudo systemctl start edge-sec-agent-backup.service`. Inspect its result and the timestamped backup directory. The SQLite backup API includes committed WAL data. Reports are archived separately. Keep an independent copy for storage failure and back up configuration, secrets and the optional RAG index separately.
- **Restore.** Select the snapshot by date. Restoring it can replace newer committed data. Pause producers, watchdog and timers, then wait for running jobs and exclude external clients. The persistent cooperative lock and recovery marker protect participating processes. Follow the [restore and recovery procedure](docs/RECOVERY_RUNBOOK.md#5-restaurar-datos-persistentes) before reopening access.
- **Update.** Integrate on `main` and deploy from `stable`. The updater backs up the old state, validates the candidate, restarts the agent and checks global health. An unsuccessful update attempts to roll back the checkout. Restoring application data is a separate operator decision. See the [update procedure](docs/OPERATIONS.md#actualización-automática-segura-opt-in).

## Development and testing

From a Linux checkout, use a virtual environment. CI uses Python 3.11.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q tests/
.venv/bin/python -m pytest -q tests/ -m integration
.venv/bin/ruff check src/ tests/
.venv/bin/python -m mypy src/ --ignore-missing-imports
```

To try the API with disposable state, run the following from the checkout.
From a second terminal, check `curl -fsS http://127.0.0.1:5000/readyz`.
Stop Gunicorn with Ctrl+C when finished.

```bash
demo_dir=$(mktemp -d)
PATH="$PWD/.venv/bin:$PATH" EDGE_DATA_DIR="$demo_dir" EDGE_DB_PATH="$demo_dir/history.db" \
  REPORTS_DIR="$demo_dir/reports" .venv/bin/gunicorn --bind 127.0.0.1:5000 wsgi:app
```

## Further reading

- [Installation](docs/SETUP.md) · [Architecture](docs/ARCHITECTURE.md) · [Operations](docs/OPERATIONS.md) · [Recovery](docs/RECOVERY_RUNBOOK.md)
- [Cowrie](docs/HONEYPOT.md) · [Local RAG](docs/RAG.md) · [Roadmap](docs/ROADMAP.md)
- [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
