import os
import runpy
import shutil
import subprocess
import tempfile
from unittest.mock import mock_open, patch

import pytest

# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _isolate_db():
    """Usa BD temporal para evitar efectos secundarios en import de agent.py."""
    tmp = tempfile.mktemp(suffix=".db")
    os.environ["EDGE_DB_PATH"] = tmp
    yield
    os.environ.pop("EDGE_DB_PATH", None)
    try:
        os.remove(tmp)
    except OSError:
        pass


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Limpia variables que agent.py lee al cargar."""
    for k in (
        "SSH_LOG_PATHS",
        "EDGE_MODEL",
        "EDGE_MAX_TOKENS",
        "EDGE_TIMEOUT",
        "REPORTS_DIR",
        "SECRETS_PATH",
        "EDGE_SECRETS_PATH",
    ):
        monkeypatch.delenv(k, raising=False)
    yield


from src import agent


def test_open_ports_falls_back_to_ipv4_and_ipv6_listeners():
    ipv4 = "header\n0: 00000000:0016 00000000:0000 0A\n1: 00000000:ABCD 00000000:0000 01\n"
    ipv6 = "header\n0: 00000000000000000000000000000000:01BB 0:0000 0A\n"
    with (
        patch("subprocess.run", side_effect=subprocess.CalledProcessError(127, "missing")),
        patch(
            "builtins.open", side_effect=[mock_open(read_data=value)() for value in (ipv4, ipv6)]
        ),
    ):
        assert agent._listener_ports() == (["22", "443"], ["22", "443"])


# ── _compute_score ────────────────────────────────────────────────────────


class TestComputeScore:
    def test_max_score_no_issues(self):
        assert agent._compute_score(0, [], None, None) == 100

    def test_ssh_failures_penalty(self):
        assert agent._compute_score(5, [], None, None) == 90  # 5*2=10
        assert agent._compute_score(30, [], None, None) == 40  # 30*2=60
        assert agent._compute_score(50, [], None, None) == 40  # capped at 60

    def test_risk_ports_penalty(self):
        assert agent._compute_score(0, ["8080"], None, None) == 92  # 1*8=8
        assert (
            agent._compute_score(0, ["8080", "3306", "21", "23", "111"], None, None) == 60
        )  # 5*8=40 capped

    def test_allowed_ports_no_penalty(self, monkeypatch):
        monkeypatch.setenv("EDGE_EXPECTED_TCP_PORTS", "22,80,443,25,53")
        assert agent._compute_score(0, ["22", "80", "443", "25", "53"], None, None) == 100

    def test_temperature_penalty(self):
        assert agent._compute_score(0, [], 60.0, None) == 93  # (60-55)*1.5=7.5→int=7, 100-7=93
        assert agent._compute_score(0, [], 80.0, None) == 75  # (80-55)*1.5=37.5→25 capped

    def test_ram_penalty(self):
        assert agent._compute_score(0, [], None, 70.0) == 92  # (70-60)*0.8=8
        assert agent._compute_score(0, [], None, 95.0) == 75  # capped at 25

    def test_combined_penalties(self):
        score = agent._compute_score(10, ["8080"], 60.0, 70.0)
        expected = max(0, 100 - (20 + 8 + 7 + 8))
        assert score == expected

    def test_score_floor_zero(self):
        score = agent._compute_score(100, ["8080"] * 10, 100.0, 100.0)
        assert score == 0


# ── _count_ssh_failures ──────────────────────────────────────────────────


class TestCountSshFailures:
    SSH_LOG_PATHS = "/var/log/test_auth.log"

    @patch("os.path.exists", return_value=True)
    def test_counts_failed_password(self, mock_exists):
        log_content = (
            "Feb 10 10:00:00 host sshd[123]: Failed password for root from 10.0.0.1 port 22 ssh2\n"
            "Feb 10 10:01:00 host sshd[124]: Failed password for invalid user admin from 10.0.0.2 port 22 ssh2\n"
            "Feb 10 10:02:00 host sshd[125]: Accepted password for root from 10.0.0.1 port 22 ssh2\n"
        )
        with (
            patch("builtins.open", mock_open(read_data=log_content)),
            patch.dict(os.environ, {"SSH_LOG_PATHS": self.SSH_LOG_PATHS}, clear=False),
        ):
            assert agent._count_ssh_failures() == 2

    @patch("os.path.exists", return_value=True)
    def test_counts_authentication_failure(self, mock_exists):
        log_content = (
            "Feb 10 10:00:00 host sshd[123]: Authentication failure for root from 10.0.0.1 port 22\n"
            "Feb 10 10:01:00 host login[456]: authentication failure; logname= uid=0 euid=0 tty=ssh\n"
        )
        with (
            patch("builtins.open", mock_open(read_data=log_content)),
            patch.dict(os.environ, {"SSH_LOG_PATHS": self.SSH_LOG_PATHS}, clear=False),
        ):
            assert agent._count_ssh_failures() == 2

    @patch("os.path.exists", return_value=True)
    def test_mixed_log_lines(self, mock_exists):
        log_content = (
            "Feb 10 10:00:00 host sshd[123]: Failed password for root from 10.0.0.1 port 22 ssh2\n"
            "Feb 10 10:01:00 host sshd[124]: authentication failure; logname= uid=0\n"
            "Feb 10 10:02:00 host sshd[125]: Connection closed by 10.0.0.1 port 22\n"
            "Feb 10 10:03:00 host sshd[126]: Did not receive identification string from 10.0.0.2\n"
        )
        with (
            patch("builtins.open", mock_open(read_data=log_content)),
            patch.dict(os.environ, {"SSH_LOG_PATHS": self.SSH_LOG_PATHS}, clear=False),
        ):
            assert agent._count_ssh_failures() == 2

    @patch("os.path.exists", return_value=False)
    def test_no_log_files(self, mock_exists):
        assert agent._count_ssh_failures() == 0

    @patch("os.path.exists", return_value=True)
    def test_empty_log(self, mock_exists):
        with patch("builtins.open", mock_open(read_data="")):
            assert agent._count_ssh_failures() == 0

    @patch("os.path.exists", return_value=True)
    def test_oserror_handled(self, mock_exists):
        m = mock_open()
        m.side_effect = OSError("Permission denied")
        with patch("builtins.open", m):
            assert agent._count_ssh_failures() == 0


# ── _get_ram_usage_percent ───────────────────────────────────────────────


class TestGetRamUsagePercent:
    def test_typical_values(self):
        meminfo = (
            "MemTotal:       8000000 kB\nMemFree:        1000000 kB\nMemAvailable:   4000000 kB\n"
        )
        with patch("builtins.open", mock_open(read_data=meminfo)):
            pct = agent._get_ram_usage_percent()
            assert pct is not None
            assert abs(pct - 50.0) < 0.01  # (8000-4000)/8000*100 = 50

    def test_high_usage(self):
        meminfo = (
            "MemTotal:       8000000 kB\nMemFree:         500000 kB\nMemAvailable:   1000000 kB\n"
        )
        with patch("builtins.open", mock_open(read_data=meminfo)):
            pct = agent._get_ram_usage_percent()
            assert pct is not None
            assert abs(pct - 87.5) < 0.01

    def test_low_usage(self):
        meminfo = (
            "MemTotal:       8000000 kB\nMemFree:        6000000 kB\nMemAvailable:   7500000 kB\n"
        )
        with patch("builtins.open", mock_open(read_data=meminfo)):
            pct = agent._get_ram_usage_percent()
            assert pct is not None
            assert abs(pct - 6.25) < 0.01

    def test_missing_file_returns_none(self):
        with patch("builtins.open", side_effect=OSError("No such file")):
            assert agent._get_ram_usage_percent() is None

    def test_malformed_content_returns_none(self):
        with patch("builtins.open", mock_open(read_data="not a meminfo file\n")):
            assert agent._get_ram_usage_percent() is None

    def test_zero_total_returns_none(self):
        meminfo = "MemTotal:           0 kB\nMemAvailable:   4000000 kB\n"
        with patch("builtins.open", mock_open(read_data=meminfo)):
            assert agent._get_ram_usage_percent() is None


# ── _format_report ───────────────────────────────────────────────────────


class TestFormatReport:
    def test_perfect_score_no_recommendations(self):
        report = agent._format_report(100, 0, [], None, None)
        assert "Puntuación: 100/100" in report
        assert "Sistema estable" in report

    def test_ssh_failures_recommendation(self):
        report = agent._format_report(80, 10, [], None, None)
        assert "SSH fallos: 10" in report
        assert "deshabilitar login" in report

    def test_open_ports_recommendation(self):
        report = agent._format_report(90, 0, ["8080", "3306"], None, None)
        assert "Puertos abiertos: 8080, 3306" in report
        assert "cerrar servicios" in report

    def test_temperature_recommendation(self):
        report = agent._format_report(80, 0, [], 70.0, None)
        assert "Temperatura CPU: 70.0C" in report
        assert "refrigeraci" in report

    def test_ram_recommendation(self):
        report = agent._format_report(80, 0, [], None, 85.0)
        assert "RAM usado: 85.0%" in report
        assert "swap" in report

    def test_all_issues_present(self):
        report = agent._format_report(30, 15, ["8080"], 70.0, 85.0)
        assert "Puntuación: 30/100" in report
        assert "SSH fallos: 15" in report
        assert "Puertos abiertos: 8080" in report
        assert "Temperatura CPU: 70.0C" in report
        assert "RAM usado: 85.0%" in report
        assert "deshabilitar login" in report
        assert "cerrar servicios" in report
        assert "refrigeraci" in report
        assert "swap" in report

    def test_temperature_unknown(self):
        report = agent._format_report(90, 0, [], None, None)
        assert "Temperatura: desconocida" in report

    def test_ram_unknown(self):
        report = agent._format_report(90, 0, [], None, None)
        assert "RAM: desconocido" in report

    def test_no_ports(self):
        report = agent._format_report(100, 0, [], None, None)
        assert "ninguno" in report


# ── SECRETS_PATH ─────────────────────────────────────────────────────────


class TestSecretsPath:
    @pytest.fixture
    def isolated_agent(self, tmp_path, monkeypatch):
        # The updater sets both paths before pytest imports the module. Evaluate
        # defaults after environment cleanup, away from any real secrets file.
        source = tmp_path / "src" / "agent.py"
        source.parent.mkdir()
        shutil.copyfile(agent.__file__, source)
        monkeypatch.syspath_prepend(str(tmp_path))
        return source

    def test_secrets_path_is_systemd_safe(self, isolated_agent):
        path = runpy.run_path(str(isolated_agent))["SECRETS_PATH"]
        assert "/root/" not in path
        assert path.endswith("secrets.env")

    def test_secrets_path_default_derives_from_project_root(self, isolated_agent, tmp_path):
        path = runpy.run_path(str(isolated_agent))["SECRETS_PATH"]
        assert path == str(tmp_path / "secrets.env")

    def test_updater_can_isolate_secrets(self, isolated_agent, monkeypatch, tmp_path):
        target = str(tmp_path / "validation" / "secrets.env")
        monkeypatch.setenv("SECRETS_PATH", target)
        monkeypatch.setenv("EDGE_SECRETS_PATH", target)
        assert runpy.run_path(str(isolated_agent))["SECRETS_PATH"] == target


def test_distinct_reports_and_redacted_secrets(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(agent, "REPORTS_DIR", str(tmp_path))
    for save in (agent.save_report, agent.save_html_report):
        assert save("first") != save("second")
    config = tmp_path / "bad.env"
    config.write_text("hidden-value\nhidden-value!=123\n")
    monkeypatch.setenv("SECRETS_PATH", str(config))
    runpy.run_path(agent.__file__)
    assert "hidden-value" not in caplog.text


def test_recent_ssh_file_only(tmp_path, monkeypatch):
    log = tmp_path / "auth"
    log.write_text("2020-01-01T10:00:00Z Failed password\n"
                   + agent.datetime.now(agent.timezone.utc).isoformat() + " Bad password attempt\n")
    monkeypatch.setenv("SSH_LOG_PATHS", str(log))
    monkeypatch.setattr(agent, "dropbear_summary", lambda: None)
    assert agent._ssh_sample() == (1, "files_15m")


def test_tailscale_exemption_does_not_hide_wildcards(monkeypatch):
    text = "LISTEN 0 1 100.64.0.1%tailscale0:40000 *:*"
    monkeypatch.setattr(agent, "_run_command", lambda cmd: text)
    monkeypatch.delenv("EDGE_TRUST_TAILSCALE_BINDS", raising=False)
    assert agent._listener_ports()[1] == ["40000"]
    monkeypatch.setenv("EDGE_TRUST_TAILSCALE_BINDS", "1")
    assert agent._listener_ports() == (["40000"], [])
    text += "\nLISTEN 0 1 *:40000 *:*"
    assert agent._listener_ports()[1] == ["40000"]
