"""TASK-019: parser số + ngày kiểu Việt Nam (BR-10, DEC-036, DEC-048) — TC-03, TC-36."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.services.numbers import (
    DateUnparseable,
    NumberUnparseable,
    find_dates,
    find_numbers,
    parse_vn_date,
    parse_vn_number,
    parse_vn_percent,
)

# ---------- TC-03: số kiểu VN (≥ 15 ca) ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("24.843.500.000", "24843500000"),
        ("723.967.659.425,6666", "723967659425.6666"),
        ("8 tỷ", "8000000000"),
        ("8 tỉ", "8000000000"),
        ("8,5 tỷ", "8500000000"),
        ("1.200 triệu", "1200000000"),
        ("8 tỷ 500 triệu đồng", "8500000000"),
        ("1,234,567", "1234567"),
        ("1,234,567.89", "1234567.89"),
        ("432.300.000 VND", "432300000"),
        ("432.300.000 VNĐ", "432300000"),
        ("432.300.000đ", "432300000"),
        ("432 300 000 đồng", "432300000"),
        ("1.234", "1234"),
        ("723,5", "723.5"),
        ("0", "0"),
        ("-1.500.000", "-1500000"),
        ("12", "12"),
        (" 1.000.000 đồng", "1000000"),
    ],
)
def test_parse_so_hop_le(raw: str, expected: str) -> None:
    value = parse_vn_number(raw)
    assert isinstance(value, Decimal)
    assert value == Decimal(expected)


@pytest.mark.parametrize(
    "raw",
    [
        "1.5",  # một dấu chấm, không đúng 3 chữ số sau → không đoán
        "1.23",
        "1.2345",
        "1.23.456",  # nhóm nghìn sai
        "12,34,567",
        "1.234.56,7",
        "",
        "abc",
        "8 tỷ 500",  # thành phần cuối thiếu đơn vị
        "500 triệu 8 tỷ",  # đơn vị không giảm dần
        "1e9",
        "NaN",
        "1..000",
    ],
)
def test_parse_so_khong_hop_le(raw: str) -> None:
    with pytest.raises(NumberUnparseable) as exc:
        parse_vn_number(raw)
    assert exc.value.code == "NUMBER_UNPARSEABLE"


def test_phan_tram() -> None:
    assert parse_vn_percent("1,5%") == Decimal("1.5")
    assert parse_vn_percent("10 %") == Decimal("10")
    with pytest.raises(NumberUnparseable):
        parse_vn_percent("1.5%")


# ---------- TC-36: ngày kiểu VN ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12/03/2025", date(2025, 3, 12)),
        ("12-3-2025", date(2025, 3, 12)),
        ("1.3.2025", date(2025, 3, 1)),
        ("ngày 12 tháng 3 năm 2025", date(2025, 3, 12)),
        ("Ngày 05 tháng 11 năm 2024", date(2024, 11, 5)),
        ("ngày 12/03/2025", date(2025, 3, 12)),
        ("2025-03-12", date(2025, 3, 12)),
        ("29/02/2024", date(2024, 2, 29)),
    ],
)
def test_parse_ngay_hop_le(raw: str, expected: date) -> None:
    assert parse_vn_date(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["03/12", "12/03/25", "31/02/2025", "29/02/2025", "03/25/2025", "tháng 3 năm 2025", "", "12/3/20251"],
)
def test_parse_ngay_khong_hop_le(raw: str) -> None:
    with pytest.raises(DateUnparseable) as exc:
        parse_vn_date(raw)
    assert exc.value.code == "DATE_UNPARSEABLE"


# ---------- Trích mọi giá trị trong exact_quote (dùng cho BR-03 VALUE_NOT_IN_QUOTE) ----------


def test_find_numbers_trong_quote() -> None:
    quote = "Doanh thu năm 2024: 24.843.500.000 đồng; năm 2025: 8,5 tỷ."
    values = find_numbers(quote)
    assert Decimal("24843500000") in values
    assert Decimal("8500000000") in values
    assert Decimal("2024") in values
    assert Decimal("28843500000") not in values


def test_find_numbers_gop_don_vi() -> None:
    assert Decimal("8500000000") in find_numbers("Giá trị: 8 tỷ 500 triệu đồng")


def test_find_numbers_bo_qua_so_mo_ho() -> None:
    assert Decimal("1.5") not in find_numbers("tỷ lệ 1.5 phần")


def test_find_dates_trong_quote() -> None:
    quote = "Hiệu lực từ ngày 12/03/2025 đến ngày 10 tháng 7 năm 2025 (khoảng 03/12)."
    assert find_dates(quote) == [date(2025, 3, 12), date(2025, 7, 10)]


def test_find_numbers_nhom_nghin_ngan_bang_khoang_trang() -> None:
    # Bài học từ dự án tham khảo: "1 234 567" từng bị đọc thành 1
    assert Decimal(1234567) in find_numbers("Giá dự thầu: 1 234 567 đồng")
    assert Decimal(1234567) in find_numbers("Giá 1 234 567 VND")
    assert Decimal("1234567.5") in find_numbers("1 234 567,5")
    # Số điện thoại bắt đầu bằng 0 không bị gộp thành một số lớn
    assert Decimal(912345678) not in find_numbers("SĐT 0912 345 678")
