"""TASK-008: ẩn danh PII (BR-20, TC-46) — phần thuần, không DB, không mạng."""

from __future__ import annotations

import itertools

import pytest

from app.models.enums import PiiKind
from app.services.pii import (
    LLM_UNCERTAIN,
    InMemoryTokenStore,
    anonymize,
    find_spans,
    restore,
)


def kinds(text: str) -> list[tuple[PiiKind, str]]:
    return [(s.kind, s.value) for s in find_spans(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("CCCD: 001203004567", [(PiiKind.CCCD, "001203004567")]),
        ("Số căn cước công dân 001203004567.", [(PiiKind.CCCD, "001203004567")]),
        ("CMND số 123456789", [(PiiKind.CCCD, "123456789")]),
        ("Chứng minh nhân dân: 123456789", [(PiiKind.CCCD, "123456789")]),
        ("Số 001203004567 không rõ loại", []),  # thiếu từ khoá ngữ cảnh
        ("ĐT: 0912345678", [(PiiKind.PHONE, "0912345678")]),
        ("Điện thoại 0912345678", [(PiiKind.PHONE, "0912345678")]),
        ("SĐT 0912 345 678", [(PiiKind.PHONE, "0912 345 678")]),
        (
            "Liên hệ 0912 345 678 để biết thêm",
            [(PiiKind.PHONE, "0912 345 678")],
        ),  # dạng nhóm, không cần từ khoá
        ("Liên hệ 0912.345.678", [(PiiKind.PHONE, "0912.345.678")]),
        ("Tel: +84 912 345 678", [(PiiKind.PHONE, "+84 912 345 678")]),
        ("Số 0912345678 là gì", []),  # 10 số liền không từ khoá → không che
        ("Email: nguyen.van-a+x@congty.com.vn.", [(PiiKind.EMAIL, "nguyen.van-a+x@congty.com.vn")]),
    ],
)
def test_nhan_dien(text: str, expected: list[tuple[PiiKind, str]]) -> None:
    assert kinds(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "MST: 0101234567",
        "Mã số thuế 0101234567-001",
        "Mã số doanh nghiệp: 0101234567",
        "MST 0101 234 567",  # dạng nhóm nhưng có từ khoá MST gần nhất
    ],
)
async def test_khong_che_mst(text: str) -> None:
    assert await anonymize(text, InMemoryTokenStore()) == text


async def test_mst_gan_sdt_van_dung_tung_so() -> None:
    store = InMemoryTokenStore()
    out = await anonymize("ĐT: 0912345678, MST: 0101234567", store)
    assert out == "ĐT: [SDT_1], MST: 0101234567"
    # Từ khoá ĐT xa hơn 30 ký tự → không che dù có số 10 chữ số
    far = "ĐT" + " " * 40 + "0912345678"
    assert await anonymize(far, InMemoryTokenStore()) == far


async def test_token_on_dinh_cung_gia_tri_cung_token() -> None:
    store = InMemoryTokenStore()
    text = (
        "CCCD: 001203004567; ông B CCCD: 079203001234; lại CCCD: 001203004567. Mail a@x.vn và a@x.vn, b@y.vn"
    )
    out = await anonymize(text, store)
    assert (
        out
        == "CCCD: [CCCD_1]; ông B CCCD: [CCCD_2]; lại CCCD: [CCCD_1]. Mail [EMAIL_1] và [EMAIL_1], [EMAIL_2]"
    )
    assert (
        await anonymize("CCCD 001203004567", store) == "CCCD [CCCD_1]"
    )  # token giữ nguyên qua nhiều lời gọi


async def test_khu_vuc_van_ban_khong_pii_khong_doi() -> None:
    text = "Doanh thu năm 2025: 723.967.659.426 đồng; MST 0101234567; ngày 12/03/2025."
    assert await anonymize(text, InMemoryTokenStore()) == text


async def test_khu_hoi_nguyen_round_trip() -> None:
    store = InMemoryTokenStore()
    original = "Họ tên: Nguyễn Văn A, CCCD: 001203004567, SĐT: 0912 345 678, email: a@congty.vn."
    anon = await anonymize(original, store)
    assert "001203004567" not in anon and "0912 345 678" not in anon and "a@congty.vn" not in anon
    restored = await restore(anon, store)
    assert restored.text == original and restored.unknown_tokens == () and restored.uncertain == []


async def test_token_la_giu_nguyen_va_bao_llm_uncertain() -> None:
    store = InMemoryTokenStore()
    await anonymize("CCCD 001203004567", store)
    r = await restore("Có [CCCD_1] và [CCCD_9] và [SDT_2], lại [CCCD_9]", store)
    assert r.text == "Có 001203004567 và [CCCD_9] và [SDT_2], lại [CCCD_9]"
    assert r.unknown_tokens == ("[CCCD_9]", "[SDT_2]")
    assert r.uncertain == [LLM_UNCERTAIN]


async def test_anonymize_idempotent_tren_van_ban_da_an_danh() -> None:
    store = InMemoryTokenStore()
    once = await anonymize("CCCD: 001203004567", store)
    assert await anonymize(once, store) == once


def test_khong_chong_lan() -> None:
    spans = find_spans("Mail 0912345678@gmail.com ĐT 0912345678")
    assert [(s.kind, s.value) for s in spans] == [
        (PiiKind.EMAIL, "0912345678@gmail.com"),
        (PiiKind.PHONE, "0912345678"),
    ]
    assert all(a.end <= b.start for a, b in itertools.pairwise(spans))
