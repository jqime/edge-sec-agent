"""Read short-lived aggregate counters without access to journald or Fail2Ban."""

import json
import time
from pathlib import Path

SUMMARY = Path("/run/edge-sec-auth/summary.json")


def dropbear_summary() -> tuple[int, int] | None:
    try:
        data = json.loads(SUMMARY.read_bytes())
        stamp = data["monotonic"]
        if type(stamp) not in (int, float) or not 0 <= time.monotonic() - stamp <= 300:
            return None
        failures, banned = data["failures"], data["banned"]
        if type(failures) is int and type(banned) is int and min(failures, banned) >= 0:
            return failures, banned
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    return None
