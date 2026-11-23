"""Điểm vào worker: `python -m app.workers.runner` (docs/05, DEC-054, DEC-055).

Vòng lặp hàng đợi `pipeline_steps` (luồng HEAVY/LLM) được viết ở TASK-010. Hiện tại worker
chỉ kiểm cấu hình rồi chờ tín hiệu dừng, để stack compose khởi động được.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import get_settings

logger = logging.getLogger("dauthau.worker")


async def run(stop: asyncio.Event | None = None) -> None:
    settings = get_settings()  # cấu hình sai → dừng ngay, không chạy nửa vời
    stop = stop or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    logger.warning(
        "Hàng đợi chưa được cài (TASK-010) — worker chờ tín hiệu dừng (HEAVY=%d, LLM=%d).",
        settings.HEAVY_CONCURRENCY,
        settings.LLM_CONCURRENCY,
    )
    await stop.wait()
    logger.info("Worker dừng.")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run())


if __name__ == "__main__":
    main()
