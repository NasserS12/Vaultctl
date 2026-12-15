import subprocess
from unittest.mock import MagicMock, patch

import pytest

from modules.system_scan import (
    get_os_pretty_name,
    get_package_counts,
    get_snap_updates,
    parse_upgradable,
    show_pending_updates,
    show_snap_status,
)


def test_get_os_pretty_name_extracts_correct_value(tmp_path):
    fake_file = tmp_path / "os-release"
    fake_file.write_text('PRETTY_NAME="Ubuntu 24.04.1 LTS"\n')

    result = get_os_pretty_name(str(fake_file))

    assert result == "Ubuntu 24.04.1 LTS"


@patch("modules.system_scan.subprocess.run")
def test_get_package_counts_parses_dpkg_and_snap(mock_run):
    dpkg_result = MagicMock()
    dpkg_result.stdout = "installed\ninstalled\ninstalled\n"

    snap_result = MagicMock()
    snap_result.stdout = "Name  Version  Rev\npkg1  1.0  1\npkg2  2.0  2\n"

    mock_run.side_effect = [dpkg_result, snap_result]

    result = get_package_counts()

    assert result == "3 (dpkg), 2 (snap)"


APT_OUTPUT = (
    "Listing...\n"
    "apt/resolute-updates 3.2.2 amd64 [upgradable from: 3.2.1]\n"
    "code/stable 1.151.0 amd64 [upgradable from: 1.149.0]\n"
    "libgphoto2-l10n/resolute-security,resolute-security 2.5 all "
    "[upgradable from: 2.4]\n"
    "sudo/resolute-updates,resolute-security 1.9.17 amd64 "
    "[upgradable from: 1.9.16]\n"
)


def test_parse_upgradable_separates_security_from_other():
    security, other = parse_upgradable(APT_OUTPUT)
    assert security == ["libgphoto2-l10n", "sudo"]
    assert other == ["apt", "code"]


def test_parse_upgradable_ignores_security_in_package_name():
    line = "libapache2-mod-security2/resolute-updates 2.9 amd64 [x]\n"
    assert parse_upgradable(line) == ([], ["libapache2-mod-security2"])


def test_parse_upgradable_empty_output():
    assert parse_upgradable("Listing...\n") == ([], [])


@patch("modules.system_scan.subprocess.run")
def test_pending_updates_names_only_security_packages(mock_run, capsys):
    mock_run.return_value = MagicMock(stdout=APT_OUTPUT)
    show_pending_updates()
    out = capsys.readouterr().out
    assert "→ sudo" in out
    assert "→ libgphoto2-l10n" in out
    assert "→ apt" not in out
    assert "... and 2 other update(s)" in out


@patch("modules.system_scan.subprocess.run")
def test_pending_updates_without_security(mock_run, capsys):
    mock_run.return_value = MagicMock(
        stdout="apt/resolute-updates 3.2.2 amd64 [x]\n")
    show_pending_updates()
    out = capsys.readouterr().out
    assert "1 update(s) pending" in out
    assert "No security updates pending" in out
    assert "→" not in out


def _security_lines(n):
    return "".join(
        f"pkg{i}/resolute-security 1.0 amd64 [x]\n" for i in range(n))


@patch("modules.system_scan.subprocess.run")
def test_pending_updates_lists_all_security_at_the_limit(mock_run, capsys):
    mock_run.return_value = MagicMock(stdout=_security_lines(5))
    show_pending_updates()
    out = capsys.readouterr().out
    assert out.count("→") == 5
    assert "more security" not in out


@patch("modules.system_scan.subprocess.run")
def test_pending_updates_caps_security_list_above_the_limit(mock_run, capsys):
    mock_run.return_value = MagicMock(stdout=_security_lines(12))
    show_pending_updates()
    out = capsys.readouterr().out
    assert "12 security update(s)" in out
    assert out.count("→") == 5
    assert "... and 7 more security update(s)" in out


def _snap_refresh(n):
    header = "Name  Version  Rev  Size  Publisher  Notes\n"
    return MagicMock(returncode=0, stdout=header + "".join(
        f"snap{i}  1.0  {i}  5MB  canonical**  -\n" for i in range(n)))


@pytest.mark.parametrize("stdout", ["", "All snaps up to date.\n"])
@patch("modules.system_scan.subprocess.run")
def test_get_snap_updates_none_pending(mock_run, stdout):
    mock_run.return_value = MagicMock(returncode=0, stdout=stdout)
    assert get_snap_updates() == []


@patch("modules.system_scan.subprocess.run")
def test_get_snap_updates_failure_is_not_up_to_date(mock_run):
    mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="err")
    assert get_snap_updates() is None
    mock_run.side_effect = subprocess.TimeoutExpired("snap", 5)
    assert get_snap_updates() is None


def _snap_status_output(refresh, capsys):
    active = MagicMock(stdout="active\n")
    installed = MagicMock(returncode=0, stdout=(
        "Name Version Rev\nsnap0 1.0 1\nuptodate 1.0 1\n"))
    with patch("modules.system_scan.shutil.which", return_value="/usr/bin/snap"), \
            patch("modules.system_scan.subprocess.run",
                  side_effect=[active, installed, refresh]):
        show_snap_status()
    return capsys.readouterr().out


def test_snap_status_lists_only_snaps_with_updates(capsys):
    out = _snap_status_output(_snap_refresh(5), capsys)
    assert out.count("→") == 5
    assert "uptodate" not in out
    assert "more update(s)" not in out


def test_snap_status_caps_the_list(capsys):
    out = _snap_status_output(_snap_refresh(9), capsys)
    assert "9 update(s) available" in out
    assert out.count("→") == 5
    assert "... and 4 more update(s)" in out


def test_snap_status_all_up_to_date(capsys):
    out = _snap_status_output(_snap_refresh(0), capsys)
    assert "All up to date" in out
    assert "→" not in out


def test_snap_status_reports_failed_check(capsys):
    out = _snap_status_output(subprocess.TimeoutExpired("snap", 5), capsys)
    assert "Could not check for updates" in out
    assert "All up to date" not in out
