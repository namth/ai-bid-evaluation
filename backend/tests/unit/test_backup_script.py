"""TASK-028: deploy/backup.sh — dump hợp lệ, xoay vòng 7 ngày + 4 tuần, không ghi đè khi dump hỏng (docs/15).

`docker` được thay bằng script giả trong PATH; không đụng Postgres thật.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "backup.sh"
FAKE_DOCKER = """#!/usr/bin/env bash
case "$*" in
  *pg_dump*) [[ -n "${FAKE_DUMP_FAIL:-}" ]] || printf 'PGDMP-fake' ;;
  *pg_restore*) grep -q PGDMP ;;
  *) exit 2 ;;
esac
"""

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("rsync") is None, reason="cần bash + rsync"
)


def _run(tmp: Path, today: str, weekday: int, **env: str) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    full_env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "BACKUP_DIR": str(tmp / "backup"),
        "DATA_DIR": str(tmp / "data"),
        "BACKUP_TODAY": today,
        "BACKUP_WEEKDAY": str(weekday),
        **env,
    }
    return subprocess.run(  # noqa: S603
        ["bash", str(SCRIPT)],  # noqa: S607
        env=full_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _names(d: Path) -> list[str]:
    return sorted(p.name for p in d.iterdir())


def test_bash_cu_phap_hop_le() -> None:
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)  # noqa: S603, S607


def test_xoay_vong_ngay_va_tuan(tmp_path: Path) -> None:
    (tmp_path / "data" / "uploads").mkdir(parents=True)
    (tmp_path / "data" / "uploads" / "a.pdf").write_text("x")
    for day in range(1, 13):  # 12 ngày liên tiếp, ngày 7 là Chủ nhật
        r = _run(tmp_path, f"202603{day:02d}", ((day - 1) % 7) + 1)
        assert r.returncode == 0, r.stdout + r.stderr
    daily = _names(tmp_path / "backup" / "db" / "daily")
    assert daily == [f"dauthau-202603{d:02d}.dump" for d in range(6, 13)]
    assert _names(tmp_path / "backup" / "db" / "weekly") == ["dauthau-20260307.dump"]
    assert (tmp_path / "backup" / "data" / "uploads" / "a.pdf").read_text() == "x"


def test_giu_toi_da_4_ban_tuan(tmp_path: Path) -> None:
    for week in range(6):
        r = _run(tmp_path, f"2026{week + 1:02d}01", 7)
        assert r.returncode == 0, r.stderr
    assert _names(tmp_path / "backup" / "db" / "weekly") == [
        f"dauthau-2026{m:02d}01.dump" for m in range(3, 7)
    ]


def test_dump_hong_khong_ghi_de_ban_cu(tmp_path: Path) -> None:
    assert _run(tmp_path, "20260301", 1).returncode == 0
    good = tmp_path / "backup" / "db" / "daily" / "dauthau-20260301.dump"
    r = _run(tmp_path, "20260301", 1, FAKE_DUMP_FAIL="1")
    assert r.returncode == 1 and "LỖI" in r.stdout
    assert good.read_text() == "PGDMP-fake"
    assert _names(good.parent) == ["dauthau-20260301.dump"]
