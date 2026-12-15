from unittest.mock import MagicMock, patch

from modules.system_scan import (
    get_os_pretty_name,
    get_package_counts,
    parse_upgradable,
    show_pending_updates,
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
    mock_run.return_value = MagicMock(stdout=_security_lines(8))
    show_pending_updates()
    out = capsys.readouterr().out
    assert out.count("→") == 8
    assert "more security" not in out


@patch("modules.system_scan.subprocess.run")
def test_pending_updates_caps_security_list_above_the_limit(mock_run, capsys):
    mock_run.return_value = MagicMock(stdout=_security_lines(12))
    show_pending_updates()
    out = capsys.readouterr().out
    assert "12 security update(s)" in out
    assert out.count("→") == 8
    assert "... and 4 more security update(s)" in out
