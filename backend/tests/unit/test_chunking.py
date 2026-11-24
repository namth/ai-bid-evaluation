"""TASK-011: chia chunk, kế hoạch cụm trang, khoá bước."""

from __future__ import annotations

import uuid

import pytest

from app.services import ingest
from app.services.pipeline import StepError


def test_trang_rong_khong_co_chunk() -> None:
    assert ingest.chunk_text("") == [] and ingest.chunk_text("  \n\t ") == []


def test_trang_ngan_la_mot_chunk() -> None:
    assert ingest.chunk_text("Nhà thầu  có\tdoanh thu 10 tỷ.") == ["Nhà thầu có doanh thu 10 tỷ."]


def test_trang_dai_cat_theo_cau_co_chong_lap() -> None:
    sentence = "Nhà thầu phải có hợp đồng tương tự trong vòng ba năm gần đây. "
    text = sentence * 60  # ~3700 ký tự
    chunks = ingest.chunk_text(text)
    assert len(chunks) >= 3
    assert all(len(c) <= ingest.CHUNK_MAX_CHARS for c in chunks)
    # chồng lấn: đuôi chunk trước xuất hiện ở đầu chunk sau
    assert chunks[0][-50:].strip()[:20] in chunks[1]
    # không mất nội dung
    assert "".join(chunks).count("hợp đồng tương tự") >= 60


def test_cau_khong_dau_cham_van_cat_cung() -> None:
    chunks = ingest.chunk_text("x" * 4000)
    assert all(len(c) <= ingest.CHUNK_MAX_CHARS for c in chunks)
    assert sum(len(c) for c in chunks) >= 4000


@pytest.mark.parametrize(
    ("count", "size", "expected"),
    [(1, 8, [(1, 1)]), (8, 8, [(1, 8)]), (9, 8, [(1, 8), (9, 9)]), (500, 8, None)],
)
def test_ke_hoach_cum(count: int, size: int, expected: list[tuple[int, int]] | None) -> None:
    got = ingest.plan_batches(count, size)
    if expected is not None:
        assert got == expected
    else:
        assert len(got) == 63 and got[-1] == (497, 500)


def test_khoa_buoc_va_cum_cua_trang() -> None:
    doc = uuid.uuid4()
    assert ingest.parse_batch_key(ingest.batch_key(doc, 9, 16)) == (9, 16)
    assert (
        ingest.batch_start_of(1, 8) == 1
        and ingest.batch_start_of(8, 8) == 1
        and ingest.batch_start_of(9, 8) == 9
    )
    with pytest.raises(StepError):
        ingest.parse_batch_key("khong-hop-le")
