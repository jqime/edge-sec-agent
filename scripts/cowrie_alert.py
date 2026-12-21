"""Deliver bounded Cowrie batches. Never log the token, messages or API response."""

import argparse
import fcntl
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

EVENTS = {
    "cowrie.session.connect",
    "cowrie.login.failed",
    "cowrie.login.success",
    "cowrie.command.input",
}


def send(text: str) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    data = urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
    with urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=10) as response:
        payload = json.load(response)
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise ValueError("Telegram rejected the request")


def atomic_write(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        try:
            out.write(text)
            out.flush()
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def process(log: Path, state: Path, window: int) -> int:
    offset_file = state / "cowrie_alert.state"
    seen_file = state / "cowrie_alert.seen"
    identity_file = state / "cowrie_alert.inode"
    offset = int(offset_file.read_text()) if offset_file.exists() else 0
    original_offset = offset
    now = int(time.time())
    seen = {}
    if seen_file.exists():
        for entry in seen_file.read_text().splitlines():
            ip, timestamp = entry.split()
            if 0 <= now - int(timestamp) < window:
                seen[ip] = int(timestamp)
    sent = 0
    with log.open("rb") as stream:
        info = os.fstat(stream.fileno())
        identity = f"{info.st_dev}:{info.st_ino}"
        if identity_file.exists() and identity_file.read_text() != identity:
            offset = 0
        stream.seek(offset if 0 <= offset <= info.st_size else 0)
        position = stream.tell()
        for _ in range(1000):
            line = stream.readline(1024 * 1024 + 1)
            if len(line) > 1024 * 1024:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(65536)
                if not line:
                    break
                position = stream.tell()
                continue
            if not line.endswith(b"\n"):
                break
            position = stream.tell()
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict) or str(event.get("eventid")) not in EVENTS:
                continue
            ip = event.get("src_ip")
            if not isinstance(ip, str) or not ip or len(ip) > 64 or len(ip.split()) != 1 or ip.strip() != ip:
                continue
            if ip in seen:
                continue
            detail = event.get("input") or event.get("username") or event.get("session") or "n/d"
            send(
                f"Honeypot Cowrie · {event['eventid']}\nOrigen {ip[:64]}\n"
                f"Detalle {str(detail)[:500]}\nHora {str(event.get('timestamp', ''))[:40]}"
            )
            seen[ip] = now
            sent += 1
            # A later rejected request must not suppress itself or lose this receipt.
            atomic_write(seen_file, "".join(f"{key} {ts}\n" for key, ts in seen.items()))
            if sent >= 5:
                break
    if original_offset != position or not offset_file.exists():
        atomic_write(offset_file, f"{position}\n")
    if not identity_file.exists() or identity_file.read_text() != identity:
        atomic_write(identity_file, identity)
    return sent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-delivery", action="store_true")
    args = parser.parse_args()
    if args.test_delivery:
        send("Edge Security Agent · Prueba de entrega")
        print("Telegram aceptó el mensaje de prueba.")
        return 0
    state = Path(os.environ["COWRIE_ALERT_STATE_DIR"])
    state.mkdir(parents=True, exist_ok=True)
    with (state / "cowrie_alert.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        sent = process(
            Path(os.environ["COWRIE_LOG"]), state, int(os.environ["COWRIE_ALERT_SUPPRESS"])
        )
        print(f"Avisos aceptados por Telegram: {sent}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - prevent URLs with bot tokens from reaching the journal
        print(
            f"Error en alertas de Cowrie ({type(exc).__name__}). Comprueba la configuración y el servicio.",
            file=sys.stderr,
        )
        sys.exit(1)
