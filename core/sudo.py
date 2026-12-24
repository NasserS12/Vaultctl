"""Sudo / privilege helpers."""
import os
import subprocess

from core.logging_setup import logger
from ui.colors import RED, RESET, YELLOW


def check_sudo():
    """Checks for root privileges. Returns True if authenticated."""
    has_sudo_cache = subprocess.run(
        ['/usr/bin/sudo', '-n', 'true'], capture_output=True
    ).returncode == 0

    if os.getuid() == 0 or has_sudo_cache:
        return True
    print(
        f"{YELLOW}[!] This action requires root privileges. "
        f"Please authenticate...{RESET}")
    try:
        result = subprocess.run(['/usr/bin/sudo', '-v'], check=False)
        success = result.returncode == 0
        if success:
            logger.info("sudo authentication successful.")
        else:
            logger.warning("sudo authentication failed.")
        return success
    except (KeyboardInterrupt, EOFError):
        print(f"\n{RED}[X] Authentication cancelled.{RESET}")
        logger.warning("sudo authentication cancelled by user.")
        return False
