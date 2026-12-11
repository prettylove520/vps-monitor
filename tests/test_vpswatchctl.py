"""deploy/vpswatchctl.sh against fake releases, a fake systemctl and a fake health check. Linux only."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="server script runs on Linux")
SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "vpswatchctl.sh"

FAKE_MAIN = """import os, sys
VERSION = "{version}"
def main():
    cmd = sys.argv[1]
    if cmd == "version":
        print(VERSION)
    elif cmd == "has-password":
        return 0
    elif cmd == "import-v0":
        open(os.path.join(os.environ["VPSWATCH_DATA"], "imported"), "w").write(sys.argv[2])
    return 0
"""


def fake_wheel(folder: Path, version: str) -> None:
    """A wheel named vpswatch whose console script only knows `version`, `has-password` and `import-v0`."""
    name = f"vpswatch-{version}-py3-none-any.whl"
    info = f"vpswatch-{version}.dist-info"
    files = {
        "vpswatch_fake/__init__.py": FAKE_MAIN.format(version=version),
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: vpswatch\nVersion: {version}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": "[console_scripts]\nvpswatch = vpswatch_fake:main\n",
    }
    with zipfile.ZipFile(folder / name, "w") as z:
        for path, text in files.items():
            z.writestr(path, text)
        z.writestr(f"{info}/RECORD", "".join(f"{p},,\n" for p in files) + f"{info}/RECORD,,\n")
    digest = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    with open(folder / "SHA256SUMS", "a") as f:
        f.write(f"{digest}  {name}\n")


@pytest.fixture
def box(tmp_path):
    releases = tmp_path / "dist"
    releases.mkdir()
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        fake_wheel(releases, version)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/systemctl.log\n')
    (bin_dir / "health").write_text('#!/bin/sh\ncase " $BAD " in *" $1 "*) exit 1;; esac\nexit 0\n')
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    v0 = tmp_path / "v0"
    v0.mkdir()
    sqlite3.connect(v0 / "watch.db").execute("CREATE TABLE tasks(id INTEGER)").connection.commit()
    (v0 / "encryption.key").write_text("00" * 32)
    data = tmp_path / "data"
    env = {
        **os.environ,
        "VPSWATCH_ALLOW_NONROOT": "1",
        "APP": str(tmp_path / "app"),
        "DATA": str(data),
        "ENV_FILE": str(tmp_path / "vpswatch.env"),
        "BACKUPS": str(tmp_path / "backups"),
        "UNIT_DIR": str(tmp_path),
        "CTL_PATH": str(tmp_path / "vpswatchctl"),
        "SYSTEMCTL": str(bin_dir / "systemctl"),
        "HEALTH_CHECK": str(bin_dir / "health"),
        "PYTHON": sys.executable,
        "OWNER": subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip(),
        "AS_OWNER": "env",
        "V0_DATA": str(v0),
        "V0_ENV": str(tmp_path / "v0.env"),
        "BAD": "",
    }

    def run(*args: str, bad: str = "") -> subprocess.CompletedProcess[str]:
        cmd = ["bash", str(SCRIPT), args[0], "--from", str(releases), *args[1:]]
        return subprocess.run(cmd, env={**env, "BAD": bad}, capture_output=True, text=True, timeout=300)

    return tmp_path, run


def current(tmp: Path) -> str:
    return os.readlink(tmp / "app" / "current")


def test_install_upgrade_rollback(box):
    tmp, run = box
    r = run("install", "1.0.0")
    assert r.returncode == 0, r.stderr + r.stdout
    assert current(tmp) == "releases/1.0.0"
    assert (tmp / "data" / "imported").read_text().endswith("/watch.db")  # v0.6 data imported from a backup copy
    log = (tmp / "systemctl.log").read_text()
    assert "disable --now vps-watch-web" in log and "enable --now vpswatch" in log
    assert f"ExecStart={tmp}/app/current/bin/vpswatch serve" in (tmp / "vpswatch.service").read_text()
    assert "VPSWATCH_COOKIE_SECURE=1" in (tmp / "vpswatch.env").read_text()
    assert run("install", "1.0.0").returncode != 0  # second install refuses; upgrade is the way

    db = tmp / "data" / "vpswatch.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE marker(v TEXT)")
    conn.execute("INSERT INTO marker VALUES ('before')")
    conn.commit()
    conn.close()

    r = run("upgrade", "1.1.0")
    assert r.returncode == 0, r.stderr + r.stdout
    assert current(tmp) == "releases/1.1.0"
    assert (tmp / "app" / "previous").read_text().splitlines()[0] == "1.0.0"

    r = run("upgrade", "1.2.0", bad="1.2.0")  # the new version does not come up
    assert r.returncode != 0 and "已退回 v1.1.0" in r.stderr
    assert current(tmp) == "releases/1.1.0"

    conn = sqlite3.connect(db)
    conn.execute("PRAGMA user_version=9")  # the upgrade changed the schema
    conn.execute("UPDATE marker SET v='after'")
    conn.commit()
    conn.close()
    r = run("rollback")
    assert r.returncode != 0 and "--yes" in r.stderr and current(tmp) == "releases/1.1.0"
    r = run("rollback", "--yes")
    assert r.returncode == 0, r.stderr + r.stdout
    assert current(tmp) == "releases/1.0.0"
    assert sqlite3.connect(db).execute("SELECT v FROM marker").fetchone()[0] == "before"


def test_bad_checksum_changes_nothing(box):
    tmp, run = box
    assert run("install", "1.0.0").returncode == 0
    sums = tmp / "dist" / "SHA256SUMS"
    lines = [("0" * 64 + line[64:]) if "1.1.0" in line else line for line in sums.read_text().splitlines()]
    sums.write_text("\n".join(lines) + "\n")
    r = run("upgrade", "1.1.0")
    assert r.returncode != 0 and "校验失败" in r.stderr
    assert current(tmp) == "releases/1.0.0" and not (tmp / "app" / "releases" / "1.1.0").exists()


def test_revert_to_v0(box):
    tmp, run = box
    assert run("install", "1.0.0").returncode == 0
    assert run("revert-v0").returncode == 0
    log = (tmp / "systemctl.log").read_text()
    assert "disable --now vpswatch" in log and "enable --now vps-watch-web" in log
