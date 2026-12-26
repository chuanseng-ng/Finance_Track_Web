#!/usr/bin/env python3
"""Container entrypoint: fix data-dir ownership, then drop root privileges.

When the container starts as root (the default), this script:

1. reads ``PUID`` / ``PGID`` (default: the image's ``appuser``, 100:101),
2. ``chown``s ``FINANCE_DB_DIR`` (``/app/data``) to that uid:gid when it is
   owned by someone else, e.g. a root-owned host bind mount on a NAS,
3. drops to that uid:gid and ``exec``s the command (waitress by default).
   If a config file is mounted at ``/app/src/cfg/user_config.yaml`` that the
   uid:gid cannot read, it exits with one line saying how to fix it, instead
   of the app crashing with a traceback.

When the container already runs as a non-root user (``docker run --user``),
the command is exec'd unchanged. The privilege drop uses ``os.setuid`` rather
than ``su-exec``/``gosu`` so the image needs no extra packages.
"""

from __future__ import annotations

import os
import sys

DEFAULT_UID = 100  # appuser, created in the Dockerfile
DEFAULT_GID = 101  # appgroup
DEFAULT_DATA_DIR = "/app/data"
CONFIG_FILE = "/app/src/cfg/user_config.yaml"


def log(message: str) -> None:
    """Write a prefixed line to stderr (shows up in `docker logs`)."""
    print(f"entrypoint: {message}", file=sys.stderr, flush=True)


def parse_id(name: str, default: int) -> int:
    """Return the numeric id in env var *name*, or *default* when unset."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit():
        raise ValueError(f"{name} must be a non-negative integer, got {raw!r}")
    return int(raw)


def ensure_ownership(path: str, uid: int, gid: int) -> None:
    """chown *path* recursively to uid:gid unless its top level already matches.

    Failures (e.g. NFS root_squash) are logged, not fatal: the app's own
    startup check then reports the unwritable directory.
    """
    try:
        os.makedirs(path, exist_ok=True)
        st = os.stat(path)
        if (st.st_uid, st.st_gid) == (uid, gid):
            return
        log(f"chown -R {uid}:{gid} {path} (was {st.st_uid}:{st.st_gid})")
        os.chown(path, uid, gid)
        for root, dirs, files in os.walk(path):
            for name in dirs + files:
                os.lchown(os.path.join(root, name), uid, gid)
    except OSError as exc:
        log(f"warning: could not chown {path} to {uid}:{gid}: {exc}")


def drop_privileges(uid: int, gid: int) -> None:
    """Switch the process to uid:gid with no supplementary groups."""
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)


def check_config_readable(present: bool, path: str, uid: int, gid: int) -> bool:
    """Return False (after logging the fix) if *path* is present but unreadable.

    *present* is checked while still root (the app's user may not even be able
    to see the file); this runs after the privilege drop, so ``os.access``
    answers for the app's user.
    """
    if not present or os.access(path, os.R_OK):
        return True
    log(
        f"error: the app runs as {uid}:{gid} and cannot read {path} "
        "(Permission denied). Either set PUID/PGID to the owner of the "
        "mounted file (on the host: id -u; id -g), or give it to "
        f"{uid}:{gid}: chown {uid}:{gid} <file> && chmod 400 <file>."
    )
    return False


def main(argv: list[str]) -> int:
    """Prepare the container and exec the command in *argv*."""
    if not argv:
        log("no command given")
        return 2
    if os.geteuid() == 0:
        try:
            uid = parse_id("PUID", DEFAULT_UID)
            gid = parse_id("PGID", DEFAULT_GID)
        except ValueError as exc:
            log(f"error: {exc}")
            return 2
        if uid == 0:
            log("warning: PUID=0, running the app as root (not recommended)")
        else:
            data_dir = os.environ.get("FINANCE_DB_DIR") or DEFAULT_DATA_DIR
            ensure_ownership(data_dir, uid, gid)
            config_present = os.path.exists(CONFIG_FILE)
            drop_privileges(uid, gid)
            if not check_config_readable(config_present, CONFIG_FILE, uid, gid):
                return 1
    os.execvp(argv[0], argv)
    return 1  # pragma: no cover - execvp only returns by raising


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
