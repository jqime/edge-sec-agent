"""Regression cases for the public installer entry points, using no system state."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("entry", ["scripts/bootstrap_debian_arm64.sh", "install.sh"])
def test_preview_preserves_absent_install_root(tmp_path, entry):
    # On a non-ARM machine a preview must reject the platform. Either outcome
    # must leave an absent target absent and keep the input checkout untouched.
    target = tmp_path / "missing" / "target"
    proc = subprocess.run(
        [
            str(ROOT / entry),
            "--dry-run",
            "--repo-url",
            str(ROOT),
            "--channel",
            "HEAD",
            "--install-root",
            str(target),
        ],
        env={"PATH": os.defpath, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0  # HEAD is not an installable release branch/tag.
    assert not target.parent.exists()
    assert "requiere root" not in proc.stderr.lower()


def test_preview_rejects_unsupported_host_without_creating_target(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    uname = tools / "uname"
    uname.write_text("#!/bin/sh\necho x86_64\n")
    uname.chmod(0o755)
    # The published defect only created the target after a successful ref lookup.
    git = tools / "git"
    git.write_text("#!/bin/sh\nprintf '%s\\trefs/heads/stable\\n' 0123456789abcdef\n")
    git.chmod(0o755)
    target = tmp_path / "target"
    proc = subprocess.run(
        [
            str(ROOT / "scripts/bootstrap_debian_arm64.sh"),
            "--dry-run",
            "--repo-url",
            str(ROOT),
            "--channel",
            "stable",
            "--install-root",
            str(target),
        ],
        env={"PATH": f"{tools}:{os.defpath}", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0 and "ARM64" in proc.stderr
    assert not target.exists()


def test_optional_telegram_requires_config_without_consuming_events(tmp_path):
    log = tmp_path / "events.json"
    log.write_text('{"eventid":"cowrie.session.connect","src_ip":"127.0.0.1"}\n')
    state = tmp_path / "state"
    result = subprocess.run(
        [ROOT / "scripts/cowrie_alert.sh"],
        env={
            "PATH": os.defpath,
            "COWRIE_LOG": str(log),
            "COWRIE_ALERT_STATE_DIR": str(state),
            "SECRETS_PATH": str(tmp_path / "absent.env"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 78
    assert "TELEGRAM_CHAT_ID" in result.stderr
    assert not (state / "cowrie_alert.state").exists()


def test_nginx_rejects_missing_basic_auth_before_provisioning(tmp_path):
    result = subprocess.run(
        ["/bin/sh", ROOT / "docker/entrypoint.sh"],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 78
    assert "BASIC_AUTH_PASS" in result.stderr
