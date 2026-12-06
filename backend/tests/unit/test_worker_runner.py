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
    # LLM không nghe: tránh chờ DNS `.local` làm chậm dừng tiến trình
    proc = _spawn({**BASE_ENV, "LLM_BASE_URL": "http://127.0.0.1:9/v1"})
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


def test_kiem_chieu_embedding_khi_khoi_dong_tc25() -> None:
    import asyncio

    import pytest

    from app.core.config import Settings
    from app.core.llm_client import EmbeddingDimMismatch
    from app.workers import runner
    from tests.fakes.fake_llm import FakeLlm

    settings = Settings(**{**BASE_ENV, "EMBEDDING_DIM": "1024"})  # type: ignore[arg-type]
    with pytest.raises(EmbeddingDimMismatch, match="768"):
        asyncio.run(runner.startup_check(settings, FakeLlm(dim=768).client()))
    asyncio.run(runner.startup_check(settings, FakeLlm(dim=1024).client()))  # đúng chiều: không lỗi
