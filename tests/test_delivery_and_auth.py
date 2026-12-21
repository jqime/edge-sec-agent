import io
import json
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

import pytest

from scripts import cowrie_alert, dropbear_summary
from src import agent, auth_summary, sec_web


def test_private_auth_export(tmp_path, monkeypatch):
    summary = tmp_path / "summary.json"
    commands = [
        SimpleNamespace(
            stdout="Bad password attempt for test from 192.0.2.1:2222\nPubkey auth succeeded\n"
        ),
        SimpleNamespace(
            stdout="_SYSTEMD_UNIT=dropbear.service\nCurrently banned: 3\nTotal banned: 10"
        ),
    ]
    with patch("subprocess.run", side_effect=commands):
        dropbear_summary.publish(summary)
    assert "192.0.2.1" not in summary.read_text()
    monkeypatch.setattr(auth_summary, "SUMMARY", summary)
    monkeypatch.setenv("SSH_LOG_PATHS", str(tmp_path / "missing"))
    assert agent._ssh_sample() == (1, "dropbear_journal_15m")
    assert sec_web._get_fail2ban_banned_ips() == 3
    summary.write_text(
        json.dumps({"monotonic": time.monotonic() - 301, "failures": 3, "banned": 2})
    )
    assert agent._ssh_sample() == (0, "unavailable")
    summary.write_text("invalid")
    assert auth_summary.dropbear_summary() is None


def test_ssh_fallback_uses_current_bans():
    with (
        patch.object(sec_web, "dropbear_summary", return_value=None),
        patch("pathlib.Path.exists", return_value=False),
        patch(
            "subprocess.run",
            return_value=SimpleNamespace(stdout="Currently banned: 1\nTotal banned: 6"),
        ),
    ):
        assert sec_web._get_fail2ban_banned_ips() == 1


def test_telegram_rejection_keeps_position_and_retries_only_unconfirmed(tmp_path, monkeypatch):
    log = tmp_path / "events"
    log.write_text(
        '{"src_ip":"192.0.2.1","eventid":"cowrie.session.connect"}\n'
        '{"src_ip":"192.0.2.2","eventid":"cowrie.login.failed"}\n'
    )
    offset = tmp_path / "cowrie_alert.state"
    offset.write_text("0")
    send = Mock(side_effect=[None, ValueError("rejected"), None])
    monkeypatch.setattr(cowrie_alert, "send", send)
    with pytest.raises(ValueError):
        cowrie_alert.process(log, tmp_path, 300)
    assert offset.read_text() == "0"
    assert cowrie_alert.process(log, tmp_path, 300) == 1
    assert "192.0.2.2" in send.call_args.args[0]
    assert cowrie_alert.process(log, tmp_path, 300) == 0
    assert int(offset.read_text()) == log.stat().st_size


def test_literal_delivery_and_api_error(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "synthetic")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "synthetic")
    monkeypatch.setenv("COWRIE_ALERT_STATE_DIR", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["cowrie_alert", "--test-delivery"])
    with patch.object(
        cowrie_alert,
        "urlopen",
        side_effect=[io.BytesIO(b'{"ok":false}'), io.BytesIO(b'{"ok":true}')],
    ) as post:
        with pytest.raises(ValueError):
            cowrie_alert.main()
        assert cowrie_alert.main() == 0
        assert parse_qs(post.call_args.args[1].decode())["text"] == [
            "Edge Security Agent · Prueba de entrega"
        ]
    assert not list(tmp_path.iterdir())


def test_large_rotation_and_incomplete_line(tmp_path, monkeypatch):
    log = tmp_path / "events"
    log.write_text("{}\n")
    send = Mock()
    monkeypatch.setattr(cowrie_alert, "send", send)
    cowrie_alert.process(log, tmp_path, 300)
    log.rename(tmp_path / "rotated")
    log.write_text('{"src_ip":"192.0.2.3","eventid":"cowrie.session.connect"}')
    assert cowrie_alert.process(log, tmp_path, 300) == 0
    with log.open("a") as out:
        out.write("\n")
    assert cowrie_alert.process(log, tmp_path, 300) == 1
    send.assert_called_once()


def test_oversized_record_does_not_block_delivery(tmp_path, monkeypatch):
    log = tmp_path / "events"
    log.write_bytes(b"x" * (5 * 1024 * 1024))
    monkeypatch.setattr(cowrie_alert, "send", Mock())
    assert cowrie_alert.process(log, tmp_path, 300) == 0
    with log.open("ab") as out:
        out.write(b'\n[]\n\xff\n{"src_ip":"192.0.2.3","eventid":"cowrie.session.connect"}\n')
    assert cowrie_alert.process(log, tmp_path, 300) == 1
    assert cowrie_alert.process(log, tmp_path, 300) == 0
    monkeypatch.setenv("COWRIE_LOG", str(log))
    monkeypatch.setattr(sec_web, "_cache", {})
    summary = sec_web._honeypot_summary()
    assert summary["truncated"] and summary["events"] == 1
