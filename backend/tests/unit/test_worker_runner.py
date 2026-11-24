"""TASK-002: điểm vào worker khởi động được và dừng sạch khi nhận SIGTERM (compose stop)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

from tests.conftest import BASE_ENV, REPO_ROOT


def _spawn(env: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "app.workers.runner"],
        cwd=REPO_ROOT / "backend",
        env={"PATH": os.environ.get("PATH", ""), **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def test_worker_dung_sach_khi_sigterm() -> None:
    proc = _spawn(BASE_ENV)
    try:
        assert proc.stdout is not None
        deadline = time.monotonic() + 10
        line = ""
        while "Worker khởi động" not in line and time.monotonic() < deadline:
            line = proc.stdout.readline()
        assert "Worker khởi động" in line, "worker không khởi động"
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_worker_cau_hinh_sai_thi_dung_ngay() -> None:
    env = {k: v for k, v in BASE_ENV.items() if k != "DATABASE_URL"}
    proc = _spawn(env)
    out, _ = proc.communicate(timeout=10)
    assert proc.returncode != 0
    assert "DATABASE_URL" in out
