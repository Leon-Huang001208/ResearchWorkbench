"""Installed-wheel lock projection and byte-level runtime binding."""

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from app.research_web.capabilities.models import CapabilityError


def test_packaged_lock_projection_matches_the_actual_web_lock():
    from app.research_web.capabilities.pack_dependencies import LOCK_PROJECTION, runtime_identity

    projection = json.loads(LOCK_PROJECTION.read_bytes())
    lock = Path(__file__).parents[2] / "requirements/web.lock"
    assert projection["lock_sha256"] == hashlib.sha256(lock.read_bytes()).hexdigest()
    runtime = runtime_identity()
    assert runtime["lock_sha256"] == projection["lock_sha256"]
    assert {item["name"]: item["version"] for item in runtime["dependencies"]} == projection[
        "versions"
    ]
    assert all(
        item["file_count"] > 0 and len(item["closure_sha256"]) == 64
        for item in runtime["dependencies"]
    )


def test_changed_packaged_lock_identity_is_rejected(tmp_path, monkeypatch):
    from app.research_web.capabilities import pack_dependencies

    projection = tmp_path / "bad-lock.json"
    projection.write_text('{"schema":"invalid"}')
    monkeypatch.setattr(pack_dependencies, "LOCK_PROJECTION", projection)
    with pytest.raises(CapabilityError) as error:
        pack_dependencies.runtime_identity()
    assert error.value.code == "pack_runtime_unverified"


@pytest.mark.skipif(
    not os.environ.get("RWB_TEST_WHEEL"), reason="An actual locally built wheel is required"
)
def test_actual_wheel_contains_lock_and_builds_packs_without_a_checkout(tmp_path):
    wheel = Path(os.environ["RWB_TEST_WHEEL"])
    installed = tmp_path / "site-packages"
    installed.mkdir()
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert "app/research_web/capabilities/pack-runtime-lock.json" in names
        assert "app/research_web/scenarios/packs/record_contracts.py" in names
        for name in names:
            parts = Path(name).parts
            if parts[0] not in {"app", "core", "runtimes"} or name.endswith("/"):
                continue
            assert not Path(name).is_absolute() and ".." not in parts
            target = installed / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    code = f"import sys,json\nassert 'app' not in sys.modules\nsys.path.insert(0,{str(installed)!r})\nfrom app.research_web.capabilities.pack_dependencies import runtime_identity,LOCK_PROJECTION\nfrom app.research_web.capabilities.pack_resources import pack_packages\nfrom pathlib import Path\nassert not Path({str(installed / 'requirements/web.lock')!r}).exists()\nvalue=runtime_identity()\nassert LOCK_PROJECTION.is_file() and str(LOCK_PROJECTION).startswith({str(installed)!r})\nassert len(dict(pack_packages()))==9\nprint(json.dumps({{'lock_sha256':value['lock_sha256'],'dependencies':len(value['dependencies']),'packs':9}}))\n"
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["packs"] == 9


def test_windows_read_dependency_uses_birthtime_across_lstat_fstat(tmp_path, monkeypatch):
    """Regression for CPython 3.12+ Windows gh-157671: lstat/fstat disagree on st_ctime_ns."""
    from types import SimpleNamespace

    from app.research_web.capabilities import pack_dependencies

    sample = tmp_path / "dep.py"
    sample.write_bytes(b"print('ok')\n")
    real_stat = sample.lstat()

    def _stat_with(*, ctime_ns: int, birthtime_ns: int) -> SimpleNamespace:
        return SimpleNamespace(
            st_mode=real_stat.st_mode,
            st_dev=real_stat.st_dev,
            st_ino=real_stat.st_ino,
            st_size=real_stat.st_size,
            st_mtime_ns=real_stat.st_mtime_ns,
            st_ctime_ns=ctime_ns,
            st_birthtime_ns=birthtime_ns,
            st_nlink=real_stat.st_nlink,
        )

    lstat_fake = _stat_with(ctime_ns=1_000, birthtime_ns=1_000)
    fstat_fake = _stat_with(ctime_ns=2_000, birthtime_ns=1_000)
    monkeypatch.setattr(pack_dependencies.os, "name", "nt")
    monkeypatch.setattr(Path, "lstat", lambda self: lstat_fake if self == sample else real_stat)
    monkeypatch.setattr(pack_dependencies.os, "fstat", lambda _fd: fstat_fake)
    assert pack_dependencies._read_dependency(sample) == b"print('ok')\n"

    # Genuine replacement (birthtime_ns mismatch) must still fail closed on Windows.
    fstat_replaced = _stat_with(ctime_ns=2_000, birthtime_ns=9_999)
    monkeypatch.setattr(pack_dependencies.os, "fstat", lambda _fd: fstat_replaced)
    with pytest.raises(ValueError, match="dependency file changed"):
        pack_dependencies._read_dependency(sample)


def test_stdlib_origin_accepts_windows_dlls_and_rejects_site_packages(tmp_path, monkeypatch):
    """Windows stdlib C-extension .pyd modules live in <base_prefix>/DLLs."""
    from types import SimpleNamespace

    from app.research_web.capabilities import pack_import_policy

    base = tmp_path / "Python312"
    lib_dir = base / "Lib"
    dlls_dir = base / "DLLs"
    site_dir = lib_dir / "site-packages"
    lib_dir.mkdir(parents=True)
    dlls_dir.mkdir(parents=True)
    site_dir.mkdir(parents=True)
    pyd_file = dlls_dir / "unicodedata.pyd"
    pyd_file.write_bytes(b"pyd")
    site_file = site_dir / "evil.py"
    site_file.write_bytes(b"x = 1\n")

    monkeypatch.setattr(pack_import_policy.sys, "base_prefix", str(base))
    monkeypatch.setattr(
        pack_import_policy.sysconfig,
        "get_path",
        lambda key: str(lib_dir) if key in {"stdlib", "platstdlib"} else None,
    )
    assert pack_import_policy._stdlib_origin(SimpleNamespace(origin=str(pyd_file))) is True
    assert pack_import_policy._stdlib_origin(SimpleNamespace(origin=str(site_file))) is False
