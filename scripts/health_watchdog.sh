#!/usr/bin/env bash
set -euo pipefail

LIVENESS_URL="${EDGE_LIVENESS_URL:-http://127.0.0.1:5000/livez}"
SERVICE_NAME="edge-sec-agent"

if curl --fail --silent --show-error --max-time 5 "$LIVENESS_URL" >/dev/null; then
  logger -t edge-sec-agent-health "health watchdog: ok"
  exit 0
fi

logger -t edge-sec-agent-health "health watchdog: fallo detectado, reiniciando $SERVICE_NAME"
systemctl restart "$SERVICE_NAME"
exit 0
