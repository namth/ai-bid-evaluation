"""Parser số và ngày kiểu Việt Nam (BR-10, DEC-036, DEC-048).

Nguyên tắc: không đoán. Chuỗi mơ hồ → `NumberUnparseable` / `DateUnparseable`
(→ lý do `NUMBER_UNPARSEABLE` / `DATE_UNPARSEABLE`, BR-04). Không dùng float ở bất kỳ đâu.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import pairwise

__all__ = [
    "DateUnparseable",
    "NumberUnparseable",
    "find_dates",
    "find_numbers",
    "parse_vn_date",
    "parse_vn_number",
    "parse_vn_percent",
]


class NumberUnparseable(ValueError):
    code = "NUMBER_UNPARSEABLE"


class DateUnparseable(ValueError):
    code = "DATE_UNPARSEABLE"


_UNITS: dict[str, int] = {"tỷ": 9, "tỉ": 9, "triệu": 6}
# Đơn vị tiền tệ bỏ đi (dài trước ngắn để "đồng" không bị cắt còn "ồng")
_CURRENCY_RE = re.compile(r"(?i)\b(?:vnđ|vnd|việt nam đồng|đồng)\b|(?<=\d)\s*đ\b|\bđ\b")
_SPACE_RE = re.compile(r"[\s  ]+")
_UNIT_SPLIT_RE = re.compile(r"\s*(tỷ|tỉ|triệu)\b\s*", re.IGNORECASE)
_PLAIN_RE = re.compile(r"-?\d[\d.,]*")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return _SPACE_RE.sub(" ", text).strip()


def _check_groups(groups: list[str]) -> bool:
    """Nhóm nghìn: nhóm đầu 1–3 chữ số, các nhóm sau đúng 3 chữ số."""
    if not groups or not all(g.isdigit() for g in groups):
        return False
    return 1 <= len(groups[0]) <= 3 and all(len(g) == 3 for g in groups[1:])


def _parse_plain(token: str) -> Decimal:
    """Một số không đơn vị, đã bỏ khoảng trắng; áp quy tắc dấu `.`/`,` của BR-10."""
    raw = token
    negative = token.startswith("-")
    if negative:
        token = token[1:]
    if not token or not re.fullmatch(r"[\d.,]+", token) or not token[0].isdigit() or not token[-1].isdigit():
        raise NumberUnparseable(raw)
    dots, commas = token.count("."), token.count(",")
    if dots and commas:
        dec_sep = "." if token.rfind(".") > token.rfind(",") else ","
        thou_sep = "," if dec_sep == "." else "."
        int_part, _, frac = token.rpartition(dec_sep)
        if dec_sep in int_part or not frac.isdigit() or not _check_groups(int_part.split(thou_sep)):
            raise NumberUnparseable(raw)
        digits = int_part.replace(thou_sep, "") + "." + frac
    elif commas:
        parts = token.split(",")
        if commas == 1:  # kiểu VN: dấu phẩy là thập phân
            if not all(p.isdigit() for p in parts):
                raise NumberUnparseable(raw)
            digits = parts[0] + "." + parts[1]
        elif _check_groups(parts):  # ≥ 2 dấu phẩy: nghìn kiểu Anh
            digits = "".join(parts)
        else:
            raise NumberUnparseable(raw)
    elif dots:
        parts = token.split(".")
        if dots == 1 and len(parts[1]) != 3:
            raise NumberUnparseable(raw)  # "1.5": không đoán
        if not _check_groups(parts):
            raise NumberUnparseable(raw)
        digits = "".join(parts)
    else:
        digits = token
    try:
        value = Decimal(digits)
    except InvalidOperation as e:  # pragma: no cover - đã lọc ký tự ở trên
        raise NumberUnparseable(raw) from e
    if not value.is_finite():
        raise NumberUnparseable(raw)
    value = -value if negative else value
    return value + Decimal(0)  # chuẩn hoá -0 → 0


def parse_vn_number(text: str) -> Decimal:
    """`"723.967.659.425,6666"` → `Decimal("723967659425.6666")`; `"8 tỷ 500 triệu"` → 8500000000."""
    s = _CURRENCY_RE.sub(" ", _normalize(text))
    s = _normalize(s)
    if not s:
        raise NumberUnparseable(text)
    pieces = _UNIT_SPLIT_RE.split(s)
    # pieces: [số, đơn vị, số, đơn vị, ..., phần dư]
    numbers, units = pieces[0::2], [u.lower() for u in pieces[1::2]]
    if not units:
        return _parse_plain(s.replace(" ", ""))
    tail = numbers[-1].strip()
    if tail:  # "8 tỷ 500": thành phần cuối thiếu đơn vị
        raise NumberUnparseable(text)
    exps = [_UNITS[u] for u in units]
    if any(b >= a for a, b in pairwise(exps)):
        raise NumberUnparseable(text)  # đơn vị phải giảm dần
    total = Decimal(0)
    for num, exp in zip(numbers[:-1], exps, strict=True):
        part = num.strip().replace(" ", "")
        if not part:
            raise NumberUnparseable(text)
        total += _parse_plain(part).scaleb(exp)
    return total


def parse_vn_percent(text: str) -> Decimal:
    """`"1,5%"` → `Decimal("1.5")` (giá trị phần trăm, không chia 100)."""
    s = _normalize(text)
    if not s.endswith("%"):
        raise NumberUnparseable(text)
    return parse_vn_number(s[:-1])


# ---------------- Ngày ----------------

_NUMERIC_DATE_RE = re.compile(r"(?<![\d/.\-])(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})(?![\d/.\-])")
_ISO_DATE_RE = re.compile(r"(?<![\d\-])(\d{4})-(\d{2})-(\d{2})(?![\d\-])")
_TEXT_DATE_RE = re.compile(
    r"(?i)ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})(?!\d)",
)


def _make_date(y: str, m: str, d: str, raw: str) -> date:
    try:
        return date(int(y), int(m), int(d))
    except ValueError as e:
        raise DateUnparseable(raw) from e


def parse_vn_date(text: str) -> date:
    """Một chuỗi ngày: `dd/mm/yyyy`, `dd-mm-yyyy`, `dd.mm.yyyy`, `yyyy-mm-dd`, "ngày 12 tháng 3 năm 2025"."""
    s = _normalize(text)
    s = re.sub(r"(?i)^ngày\s+(?=\d{1,2}[/.\-])", "", s)
    if m := _TEXT_DATE_RE.fullmatch(s):
        return _make_date(m[3], m[2], m[1], text)
    if m := _NUMERIC_DATE_RE.fullmatch(s):
        return _make_date(m[4], m[3], m[1], text)
    if m := _ISO_DATE_RE.fullmatch(s):
        return _make_date(m[1], m[2], m[3], text)
    raise DateUnparseable(text)


def find_dates(text: str) -> list[date]:
    """Mọi ngày hợp lệ trong đoạn văn theo thứ tự xuất hiện (bỏ qua ngày mơ hồ/không tồn tại)."""
    s = _normalize(text)
    found: list[tuple[int, date]] = []
    for m in _TEXT_DATE_RE.finditer(s):
        try:
            found.append((m.start(), _make_date(m[3], m[2], m[1], m[0])))
        except DateUnparseable:
            continue
    for m in _NUMERIC_DATE_RE.finditer(s):
        try:
            found.append((m.start(), _make_date(m[4], m[3], m[1], m[0])))
        except DateUnparseable:
            continue
    for m in _ISO_DATE_RE.finditer(s):
        try:
            found.append((m.start(), _make_date(m[1], m[2], m[3], m[0])))
        except DateUnparseable:
            continue
    return [d for _, d in sorted(found, key=lambda x: x[0])]


# ---------------- Trích số trong đoạn trích (BR-03) ----------------

_NUMBER_TOKEN_RE = re.compile(
    r"(?<![\w.,])-?\d(?:[\d.,]*\d)?(?:\s*(?:tỷ|tỉ|triệu)\b)?",
    re.IGNORECASE,
)
_COMPOUND_RE = re.compile(
    r"(?<![\w.,])\d(?:[\d.,]*\d)?\s*(?:tỷ|tỉ)\b\s*\d(?:[\d.,]*\d)?\s*triệu\b",
    re.IGNORECASE,
)


# "1 234 567" (nhóm nghìn ngăn bằng khoảng trắng, hay gặp ở bảng/OCR): thêm làm ứng viên, giữ các số rời
_SPACED_RE = re.compile(r"(?<![\w.,])[1-9]\d{0,2}(?: \d{3})+(?:,\d+)?(?![\d.,]*\d)")


def find_numbers(text: str) -> list[Decimal]:
    """Mọi số parse được (BR-10) trong `text`, theo thứ tự xuất hiện; số mơ hồ bị bỏ qua.

    Dùng cho BR-03: input của tool phải bằng một trong các giá trị này.
    """
    s = _normalize(text)
    values: list[Decimal] = []
    for m in _COMPOUND_RE.finditer(s):
        try:
            values.append(parse_vn_number(m[0]))
        except NumberUnparseable:
            continue
    for m in _NUMBER_TOKEN_RE.finditer(s):
        try:
            value = parse_vn_number(m[0])
        except NumberUnparseable:
            continue
        if value not in values:
            values.append(value)
    for m in _SPACED_RE.finditer(s):
        try:
            value = parse_vn_number(m[0])
        except NumberUnparseable:
            continue
        if value not in values:
            values.append(value)
    return values
