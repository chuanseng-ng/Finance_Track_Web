#!/usr/bin/env python3
"""Container entrypoint: fix data-dir ownership, then drop root privileges.

When the container starts as root (the default), this script:

1. reads ``PUID`` / ``PGID`` (default: the image's ``appuser``, 100:101),
2. ``chown``s ``FINANCE_DB_DIR`` (``/app/data``) to that uid:gid when it is
   owned by someone else, e.g. a root-owned host bind mount on a NAS,
3. drops to that uid:gid and ``exec``s the command (waitress by default).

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
            drop_privileges(uid, gid)
    os.execvp(argv[0], argv)
    return 1  # pragma: no cover - execvp only returns by raising


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
