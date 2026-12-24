"""Central logging configuration.

Importing this module only creates `logger` (with a NullHandler) and
does no I/O, so module imports stay free of side effects. main()
calls setup_logging() once to attach the log file, and every other
module imports `logger` from here.
"""
import logging
import os
import stat

LOG_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "diagnostic_tool.log")

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"

# O_NOFOLLOW: a symlink in place of the log makes the open fail.
# O_NONBLOCK: a FIFO in place of the log can't block the open; it is
#   then refused by the regular-file check (no effect on regular files).
_OPEN_FLAGS = (
    os.O_WRONLY | os.O_APPEND | os.O_CREAT
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_CLOEXEC", 0))

logger = logging.getLogger("vaultctl")
logger.setLevel(logging.INFO)
logger.addHandler(logging.NullHandler())


class _LogFileHandler(logging.StreamHandler):
    """StreamHandler that owns its stream and closes it with itself."""

    def close(self):
        self.acquire()
        try:
            if self.stream and not self.stream.closed:
                self.stream.flush()
                self.stream.close()
        finally:
            self.release()
        super().close()


def chown_target(st, euid, environ):
    """Return (uid, gid) that the open log file should be given, or
    None to leave its owner alone.

    Only when running as root under sudo and the file is owned by
    root: it then belongs to the real user (SUDO_UID / SUDO_GID), so a
    later run without sudo can still write to it.
    """
    if euid != 0 or st.st_uid != 0:
        return None
    try:
        uid = int(environ["SUDO_UID"])
        gid = int(environ["SUDO_GID"])
    except (KeyError, ValueError):
        return None
    if uid == 0:
        return None
    return uid, gid


def _remove_file_handlers():
    for handler in list(logger.handlers):
        if isinstance(handler, _LogFileHandler):
            logger.removeHandler(handler)
            handler.close()


def setup_logging(log_file=LOG_FILE):
    """Attach `log_file` to `logger`.

    Returns None on success, or a short warning for the user; on
    failure the app keeps running without file logging. The file is
    opened once, without following symlinks, and every later step
    (checks, chown, writing) uses that open descriptor, never the path.
    """
    _remove_file_handlers()
    name = os.path.basename(log_file)
    try:
        fd = os.open(log_file, _OPEN_FLAGS, 0o600)
    except OSError as e:
        return f"Logging disabled: cannot open {name} ({e.strerror})"

    reason = None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            # A FIFO, device, or a hard link to some other file.
            reason = f"{name} is not a plain regular file"
        else:
            target = chown_target(
                st, getattr(os, "geteuid", lambda: -1)(), os.environ)
            if target:
                os.fchown(fd, *target)
            stream = os.fdopen(fd, "a", encoding="utf-8")
    except OSError as e:
        reason = f"cannot use {name} ({e.strerror})"
    if reason:
        os.close(fd)
        return f"Logging disabled: {reason}"

    handler = _LogFileHandler(stream)
    handler.setFormatter(logging.Formatter(LOG_FORMAT, LOG_DATEFMT))
    logger.addHandler(handler)
    return None
