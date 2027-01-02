"""Tests for docker/entrypoint.py (PUID/PGID handling and privilege drop)."""

import importlib.util
import os
from pathlib import Path

import pytest

if os.name != "posix":
    pytest.skip("the container entrypoint is Linux-only", allow_module_level=True)

_PATH = Path(__file__).resolve().parent.parent / "docker" / "entrypoint.py"
_spec = importlib.util.spec_from_file_location("docker_entrypoint", _PATH)
assert _spec is not None and _spec.loader is not None
entrypoint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(entrypoint)

_REAL_CHOWN = os.chown


class _Exec(Exception):
    """Raised by the fake execvp so main() stops where exec would happen."""


@pytest.fixture
def fake_os(monkeypatch, tmp_path):
    """Record privileged calls instead of performing them."""
    calls: list[tuple] = []
    os_mod = entrypoint.os

    def execvp(file, args):
        calls.append(("execvp", file, list(args)))
        raise _Exec

    monkeypatch.setattr(os_mod, "execvp", execvp)
    monkeypatch.setattr(os_mod, "setgroups", lambda g: calls.append(("setgroups", g)))
    monkeypatch.setattr(os_mod, "setgid", lambda g: calls.append(("setgid", g)))
    monkeypatch.setattr(os_mod, "setuid", lambda u: calls.append(("setuid", u)))
    monkeypatch.setattr(os_mod, "chown", lambda p, u, g: calls.append(("chown", u, g)))
    monkeypatch.setattr(
        os_mod, "lchown", lambda p, u, g: calls.append(("lchown", u, g))
    )
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("PUID", raising=False)
    monkeypatch.delenv("PGID", raising=False)
    return calls


def test_parse_id(monkeypatch):
    """Unset uses the default; digits parse; anything else is rejected."""
    monkeypatch.delenv("PUID", raising=False)
    assert entrypoint.parse_id("PUID", 100) == 100
    monkeypatch.setenv("PUID", "1026")
    assert entrypoint.parse_id("PUID", 100) == 1026
    monkeypatch.setenv("PUID", "abc")
    with pytest.raises(ValueError):
        entrypoint.parse_id("PUID", 100)


def test_non_root_execs_directly(monkeypatch, fake_os):
    """Under --user (non-root) nothing is chowned or dropped."""
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 1000)
    with pytest.raises(_Exec):
        entrypoint.main(["waitress-serve", "main:app"])
    assert fake_os == [("execvp", "waitress-serve", ["waitress-serve", "main:app"])]


def test_root_chowns_and_drops_to_puid(monkeypatch, fake_os, tmp_path):
    """As root, the data dir is chowned to PUID:PGID before dropping."""
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    monkeypatch.setenv("PUID", "1026")
    monkeypatch.setenv("PGID", "100")
    data = tmp_path / "data"
    data.mkdir()
    (data / "finance.db").touch()
    with pytest.raises(_Exec):
        entrypoint.main(["waitress-serve"])
    assert fake_os == [
        ("chown", 1026, 100),
        ("lchown", 1026, 100),
        ("setgroups", []),
        ("setgid", 100),
        ("setuid", 1026),
        ("execvp", "waitress-serve", ["waitress-serve"]),
    ]


def test_root_skips_chown_when_owner_matches(monkeypatch, fake_os, tmp_path):
    """No chown when the data dir already belongs to PUID:PGID."""
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    if (tmp_path.stat().st_uid, tmp_path.stat().st_gid) == (0, 0):
        _REAL_CHOWN(tmp_path, 4242, 4242)  # running as root (e.g. a container)
    st = tmp_path.stat()
    monkeypatch.setenv("PUID", str(st.st_uid))
    monkeypatch.setenv("PGID", str(st.st_gid))
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with pytest.raises(_Exec):
        entrypoint.main(["app"])
    assert [c[0] for c in fake_os] == ["setgroups", "setgid", "setuid", "execvp"]


def test_chown_failure_is_not_fatal(monkeypatch, fake_os, capsys):
    """A failing chown (e.g. NFS root_squash) is logged and startup continues."""
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    monkeypatch.setenv("PUID", "4242")

    def deny(*_args):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(entrypoint.os, "chown", deny)
    with pytest.raises(_Exec):
        entrypoint.main(["app"])
    assert "could not chown" in capsys.readouterr().err
    assert ("setuid", 4242) in fake_os


def test_puid_zero_stays_root(monkeypatch, fake_os, capsys):
    """PUID=0 runs as root with a warning and no privilege drop."""
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    monkeypatch.setenv("PUID", "0")
    with pytest.raises(_Exec):
        entrypoint.main(["app"])
    assert [c[0] for c in fake_os] == ["execvp"]
    assert "PUID=0" in capsys.readouterr().err


def test_invalid_puid_and_missing_command(monkeypatch, fake_os):
    """Bad PUID or an empty command exits 2 without exec."""
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    assert entrypoint.main([]) == 2
    monkeypatch.setenv("PUID", "-1")
    assert entrypoint.main(["app"]) == 2
    assert fake_os == []


def test_unreadable_config_exits_with_a_clear_message(
    monkeypatch, fake_os, tmp_path, capsys
):
    """A mounted config the app's user cannot read stops start-up with the fix."""
    cfg = tmp_path / "user_config.yaml"
    cfg.write_text("admin_username: x\n")
    monkeypatch.setattr(entrypoint, "CONFIG_FILE", str(cfg))
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    monkeypatch.setattr(entrypoint.os, "access", lambda p, mode: False)
    assert entrypoint.main(["waitress-serve"]) == 1
    assert not any(c[0] == "execvp" for c in fake_os)
    err = capsys.readouterr().err
    assert "cannot read" in err and "PUID/PGID" in err and "100:101" in err


def test_readable_or_absent_config_starts(monkeypatch, fake_os, tmp_path):
    monkeypatch.setattr(entrypoint.os, "geteuid", lambda: 0)
    monkeypatch.setattr(entrypoint, "CONFIG_FILE", str(tmp_path / "missing.yaml"))
    with pytest.raises(_Exec):
        entrypoint.main(["waitress-serve"])
    cfg = tmp_path / "user_config.yaml"
    cfg.write_text("{}\n")
    monkeypatch.setattr(entrypoint, "CONFIG_FILE", str(cfg))
    with pytest.raises(_Exec):
        entrypoint.main(["waitress-serve"])
