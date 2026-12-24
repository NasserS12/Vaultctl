"""Unit tests for core/logging_setup.py

Everything works in tmp_path; ownership calls (os.geteuid, os.fchown)
are mocked, so these tests never touch the real log or real owners.
"""
import os
import re
import signal
import stat
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.logging_setup import _LogFileHandler, chown_target, logger, setup_logging

ENV = {"SUDO_UID": "1000", "SUDO_GID": "1001"}


@pytest.fixture(autouse=True)
def clean_handlers():
    """Remove and close any handler a test added, so no open file or
    handler leaks into the next test."""
    before = list(logger.handlers)
    yield
    for handler in list(logger.handlers):
        if handler not in before:
            logger.removeHandler(handler)
            handler.close()


@pytest.fixture
def no_hang():
    """Fail instead of hanging forever if an open() ever blocks."""
    def on_alarm(signum, frame):
        pytest.fail("setup_logging() blocked")
    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(5)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, old)


def file_handlers():
    return [h for h in logger.handlers if isinstance(h, _LogFileHandler)]


def flush():
    for handler in logger.handlers:
        handler.flush()


# ---------------------------------------------------------------------------
# chown_target: who should own the log file
# ---------------------------------------------------------------------------

class TestChownTarget:
    def test_root_owned_file_under_sudo_goes_to_real_user(self):
        assert chown_target(SimpleNamespace(st_uid=0), 0, ENV) == (1000, 1001)

    @pytest.mark.parametrize("st_uid, euid, env", [
        (0, 1000, ENV),                              # not running as root
        (1000, 0, ENV),                              # already the user's
        (0, 0, {}),                                  # root, but no sudo vars
        (0, 0, {"SUDO_UID": "1000"}),                # SUDO_GID missing
        (0, 0, {"SUDO_UID": "abc", "SUDO_GID": "1"}),  # not a number
        (0, 0, {"SUDO_UID": "0", "SUDO_GID": "0"}),  # sudo from root itself
    ])
    def test_owner_left_alone(self, st_uid, euid, env):
        assert chown_target(SimpleNamespace(st_uid=st_uid), euid, env) is None


# ---------------------------------------------------------------------------
# setup_logging: normal cases
# ---------------------------------------------------------------------------

@patch("core.logging_setup.os.fchown")
@patch("core.logging_setup.os.geteuid", return_value=1000)
def test_creates_private_log_and_keeps_format(_euid, mock_fchown, tmp_path):
    log = tmp_path / "diagnostic_tool.log"

    assert setup_logging(str(log)) is None
    logger.info("hello")
    flush()

    assert re.fullmatch(
        r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[INFO\] hello\n", log.read_text())
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    mock_fchown.assert_not_called()


def test_appends_to_existing_log(tmp_path):
    log = tmp_path / "diagnostic_tool.log"
    log.write_text("old line\n")
    assert setup_logging(str(log)) is None
    logger.info("new line")
    flush()
    assert log.read_text().startswith("old line\n")
    assert log.read_text().endswith("[INFO] new line\n")


def test_info_level_and_debug_is_dropped(tmp_path):
    log = tmp_path / "diagnostic_tool.log"
    setup_logging(str(log))
    logger.debug("hidden")
    logger.info("shown")
    flush()
    assert "hidden" not in log.read_text()
    assert "shown" in log.read_text()


@patch("core.logging_setup.os.fchown")
@patch("core.logging_setup.os.geteuid", return_value=0)
def test_sudo_run_gives_log_to_real_user(_euid, mock_fchown, tmp_path, monkeypatch):
    monkeypatch.setenv("SUDO_UID", "1000")
    monkeypatch.setenv("SUDO_GID", "1001")
    log = tmp_path / "diagnostic_tool.log"
    # The tmp file is owned by the test user, not root; make the owner
    # check see a root-owned file.
    with patch("core.logging_setup.chown_target",
               wraps=lambda st, euid, env: chown_target(
                   SimpleNamespace(st_uid=0), euid, env)) as target:
        assert setup_logging(str(log)) is None

    assert target.call_args.args[1] == 0
    fd, uid, gid = mock_fchown.call_args.args
    assert isinstance(fd, int) and (uid, gid) == (1000, 1001)


def test_second_setup_replaces_the_handler(tmp_path):
    setup_logging(str(tmp_path / "a.log"))
    setup_logging(str(tmp_path / "b.log"))
    assert len(file_handlers()) == 1


# ---------------------------------------------------------------------------
# setup_logging: refused files and failures
# ---------------------------------------------------------------------------

@patch("core.logging_setup.os.fchown")
def test_symlink_is_not_followed(mock_fchown, tmp_path):
    target = tmp_path / "important"
    target.write_text("keep\n")
    log = tmp_path / "diagnostic_tool.log"
    log.symlink_to(target)

    warning = setup_logging(str(log))

    assert warning.startswith("Logging disabled: cannot open diagnostic_tool.log")
    assert target.read_text() == "keep\n"
    mock_fchown.assert_not_called()
    assert file_handlers() == []


@patch("core.logging_setup.os.fchown")
def test_hard_link_is_refused_and_fd_closed(mock_fchown, tmp_path):
    target = tmp_path / "important"
    target.write_text("keep\n")
    log = tmp_path / "diagnostic_tool.log"
    os.link(target, log)

    with patch("core.logging_setup.os.close", wraps=os.close) as mock_close:
        warning = setup_logging(str(log))

    assert warning == (
        "Logging disabled: diagnostic_tool.log is not a plain regular file")
    mock_close.assert_called_once()
    assert target.read_text() == "keep\n"
    mock_fchown.assert_not_called()
    assert file_handlers() == []


def test_fifo_without_reader_does_not_hang(tmp_path, no_hang):
    log = tmp_path / "diagnostic_tool.log"
    os.mkfifo(log)
    # Without O_NONBLOCK this open() would block forever.
    warning = setup_logging(str(log))
    assert warning.startswith("Logging disabled: cannot open diagnostic_tool.log")
    assert file_handlers() == []


def test_fifo_with_reader_is_refused_and_fd_closed(tmp_path, no_hang):
    log = tmp_path / "diagnostic_tool.log"
    os.mkfifo(log)
    reader = os.open(log, os.O_RDONLY | os.O_NONBLOCK)
    try:
        with patch("core.logging_setup.os.close", wraps=os.close) as mock_close:
            warning = setup_logging(str(log))
    finally:
        os.close(reader)
    assert warning == (
        "Logging disabled: diagnostic_tool.log is not a plain regular file")
    mock_close.assert_called_once()
    assert file_handlers() == []


def test_open_failure_returns_warning_and_app_keeps_logging(tmp_path):
    log = tmp_path / "diagnostic_tool.log"
    with patch("core.logging_setup.os.open",
               side_effect=PermissionError(13, "Permission denied")):
        warning = setup_logging(str(log))

    assert warning == (
        "Logging disabled: cannot open diagnostic_tool.log (Permission denied)")
    logger.info("must not raise")
    assert file_handlers() == []
    assert not log.exists()


@patch("core.logging_setup.chown_target", return_value=(1000, 1001))
def test_chown_failure_closes_fd(_target, tmp_path):
    log = tmp_path / "diagnostic_tool.log"
    with patch("core.logging_setup.os.fchown",
               side_effect=PermissionError(1, "Operation not permitted")), \
            patch("core.logging_setup.os.close", wraps=os.close) as mock_close:
        warning = setup_logging(str(log))

    assert warning == ("Logging disabled: cannot use diagnostic_tool.log "
                       "(Operation not permitted)")
    mock_close.assert_called_once()
    assert file_handlers() == []


def test_handler_close_closes_the_file(tmp_path):
    setup_logging(str(tmp_path / "diagnostic_tool.log"))
    handler = file_handlers()[0]
    stream = handler.stream
    logger.removeHandler(handler)
    handler.close()
    assert stream.closed


def test_import_does_not_open_a_file():
    # Before setup_logging() runs, a fresh interpreter importing the
    # module must open nothing: os.open is replaced by a tripwire.
    import subprocess
    import sys
    code = (
        "import os\n"
        "def trip(*a, **k): raise SystemExit('opened ' + str(a[0]))\n"
        "os.open = trip\n"
        "import builtins; builtins.open = trip\n"
        "import core.logging_setup as m\n"
        "assert not [h for h in m.logger.handlers\n"
        "            if isinstance(h, m._LogFileHandler)]\n")
    res = subprocess.run([sys.executable, "-c", code], cwd=os.getcwd(),
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
