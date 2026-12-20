# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

VAULTCTL is an interactive, menu-driven Python CLI for Ubuntu/Linux system diagnostics and security hardening. Python 3.12+ is required (the code uses PEP 701 f-strings, e.g. nested quotes and multi-line expressions inside `{}`). The only runtime dependency is `psutil`. Everything else shells out to system binaries.

## Commands

```bash
python3 main.py                     # run (interactive; asks whether to enable sudo at startup)
pytest tests/ -v                    # full test suite (pytest.ini sets pythonpath=. and testpaths=tests)
pytest tests/test_ssh_audit.py::TestGetSmartVal::test_active_directive_found   # single test
ruff check .                        # lint (rules E, F, I: import sorting is enforced; E501 ignored)
bandit -r . -c pyproject.toml       # security scan (tests excluded; B603/B404 skipped)
pip-audit -r requirements.txt       # dependency vulnerability audit
```

CI (`.github/workflows/`) runs on pushes and PRs to `main` and `dev`. `tests.yml` runs `ruff check .` and then pytest. `security.yml` runs Bandit, pip-audit and Gitleaks.

## Branching (Git Flow)

- `main` holds released code only; `dev` collects work for the next release.
- Feature and fix branches (`feature/<name>`, `fix/<name>`) are created from `dev`, and their PRs target **`dev`**. GitHub proposes `main` as the PR base by default, so check it.
- Only a release branch goes into `main`. On release: bump `VERSION` in `core/version.py`, merge into `main`, tag `vX.Y.Z` on `main`, publish the GitHub release, then merge `main` back into `dev`.

## Architecture

- `main.py` is only the entry point: startup privilege flow, banner, and the main menu loop. Each menu choice calls a single top-level function from `modules/` inside a `terminal_manager(echo=...)` context.
- `modules/` has one file per menu feature (`system_scan`, `process_manager`, `network_audit`, `ssh_audit`, `service_optimizer`). Each one exposes one entry function that prints a screen (using `section_header` / `footer_prompt` from `ui/terminal.py`).
- `ui/colors.py` holds the ANSI colors, the shared status badges (`OK`, `WARN`, `FAIL`, `INFO`), and `TERMINAL_WIDTH = 65`, which all layouts use. Reuse these instead of adding new color or badge strings.
- `ui/terminal.py` handles terminal state: echo on/off, flushing stdin, raw-mode Enter waiting, and y/N confirmation.
- `core/logging_setup.py` configures file logging to `diagnostic_tool.log` in the repo root when it is imported. Modules import `logger` from it.
- `core/version.py`: `VERSION` is bumped by hand on release.

### Conventions that matter

- **Terminal locking at import time:** `main.py` calls `early_lock_terminal()` right after its imports, so that keystrokes typed during startup don't leak into the first prompt. Module imports must therefore have no side effects: no I/O and no prints at import time.
- **Subprocess calls use absolute executable paths** (`/usr/bin/sudo`, `/usr/bin/systemctl`, `/usr/sbin/ufw`, `/usr/bin/ss`, ...) with list args and no shell. This satisfies Bandit B607. Any Bandit exception that is accepted is marked inline with `# nosec Bxxx`. Privileged commands are prefixed with `/usr/bin/sudo`. The program can run as a normal user, relying on the sudo credential cache primed at startup, or as root (`sudo python3 main.py`).
- **Testable logic is pulled out into pure functions**, which the tests target: `get_smart_val`, `strip_match_blocks`, `is_2fa_ssh_ready` (ssh), `parse_ss_line`, `classify_dns` (network), `parse_upgradable`, `get_snap_updates` (scan), `is_kernel_protected_pid` (process), `_strip_unit_suffix`, `_is_related_unit`, `secure_stop_service` / `CRITICAL_BLACKLIST` (services). Tests must never touch the real system. Mock `modules.<name>.subprocess.run` (and `os.name` where needed); functions that print a screen are tested by checking pytest's `capsys` output. When adding a feature, put the parsing and decision logic in a pure helper and unit-test it.
- **Update lists in the system scan:** APT security updates and Snap updates list at most `MAX_UPDATES_SHOWN` (5) package names, then "... and N more". A check that fails or times out must be reported as such, never as "up to date" (`get_snap_updates` returns `None` on failure, `[]` when nothing is pending).
- **SSH audit semantics:** the audit concatenates `/etc/ssh/sshd_config.d/*.conf` and then `/etc/ssh/sshd_config`, with `FILE_MARKER` lines between files. The **first** active occurrence of a directive wins, as in sshd. Commented lines and `Match` blocks are ignored, and when a directive is absent the caller applies sshd's default.
- **Safety guards to preserve:** `CRITICAL_BLACKLIST` in `service_optimizer.py` (systemd-*, dbus, display managers, poweroff/reboot/targets must never be masked), `KERNEL_PID_THRESHOLD = 100` in `process_manager.py`, and a `get_confirmation` prompt before every destructive action. "Neutralize" means `systemctl stop` followed by `systemctl mask --now`.
- When a feature is added or changed, keep README.md's feature table and feature details in sync.

## Status (2026-12-20)

### Done
- **v1.2.3 released** (PR #6 → `main`, tag `v1.2.3`, GitHub release marked Latest): 5 bugs fixed in the service, DNS and SSH checks.
- **PR #7 merged into `dev`:** apt security updates listed by name.
- **PR #8 merged into `dev`:** only snaps that need an update are listed; a failed snap check no longer says "All up to date". Both lists show at most 5 names.
- **CLAUDE.md** updated with changes 1–6 and committed on `docs/claude-md` (`d919ce8`). Not pushed.
- **Working rules** saved to Claude's private memory (not in the repo).

### Open issues
- `docs/claude-md` is local only: not pushed, no PR yet.
- `notes.md` is untracked and not in `.gitignore`, so it could be committed by accident.
- README says the process manager can kill "by direct PID", but the code only kills PIDs shown in the table (`modules/process_manager.py`).
- When the app runs with sudo, `diagnostic_tool.log` is created owned by root, so later runs as a normal user can't write to it.
- `get_user_home()` in `core/sudo.py` is unused.
- `VERSION` is still 1.2.3 while `dev` has unreleased features. This is expected until the release.

### Next steps, in order
1. Push `docs/claude-md` and open a PR into `dev` (check the base), then merge it once CI passes.
2. Decide what to do with `notes.md`: keep it out of git (`.gitignore`) or delete it.
3. Optionally fix the open issues above on `fix/` branches from `dev`, plan first.
4. Release v1.3.0: `release/1.3.0` from `dev`, set `VERSION = "1.3.0"`, PR into `main`, tag `v1.3.0`, publish the release, merge `main` back into `dev`.
