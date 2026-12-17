"""Publish only aggregate counters for an unprivileged agent on DietPi."""

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

OUT = Path("/run/edge-sec-auth/summary.json")
FAILURE = re.compile(
    r"^(?:Bad (?:PAM )?password attempt for |Login attempt for nonexistent user )",
    re.IGNORECASE,
)


def collect() -> dict[str, int | float]:
    log = subprocess.run(
        [
            "/usr/bin/journalctl",
            "--boot",
            "--no-pager",
            "--output=cat",
            "--since=-15min",
            "--lines=1000",
            "_SYSTEMD_UNIT=dropbear.service",
            "_COMM=dropbear",
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=8,
        check=True,
    )
    status = subprocess.run(
        ["/usr/bin/fail2ban-client", "status", "dropbear"],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    banned = re.search(r"Currently banned:\s*(\d+)", status.stdout)
    if not banned or "_SYSTEMD_UNIT=dropbear.service" not in status.stdout:
        raise ValueError("Missing Dropbear jail or journal filter")
    return {
        "monotonic": time.monotonic(),
        "failures": sum(bool(FAILURE.match(line)) for line in log.stdout.splitlines()),
        "banned": int(banned[1]),
    }


def publish(path: Path) -> None:
    data = collect()
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        try:
            json.dump(data, out)
            out.flush()
            os.fchmod(out.fileno(), 0o644)
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


if __name__ == "__main__":
    publish(OUT)
