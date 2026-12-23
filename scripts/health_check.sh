#!/usr/bin/env bash
# The optional model server does not gate local monitoring.
set -euo pipefail

for probe in livez readyz; do
  curl --fail --silent --show-error --max-time 10 "http://127.0.0.1:5000/$probe"
done
