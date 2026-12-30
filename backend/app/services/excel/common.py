"""Tiện ích dùng chung cho các bộ sinh Excel: ghi ô an toàn, kiểu dáng BR-14, tên file."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.worksheet import Worksheet

# Ký tự điều khiển không hợp lệ trong XML (openpyxl sẽ ném IllegalCharacterError)
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
MAX_CELL_CHARS = 32000

THIN = Side(style="thin", color="000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
BOLD = Font(bold=True)

# BR-14
FILL_DAT = PatternFill("solid", start_color="C6EFCE", end_color="C6EFCE")
FILL_KHONG_DAT = PatternFill("solid", start_color="FFC7CE", end_color="FFC7CE")
FILL_CAN_LAM_RO = PatternFill("solid", start_color="FFEB9C", end_color="FFEB9C")
FONT_DAT = Font(color="006100", bold=True)
FONT_KHONG_DAT = Font(color="9C0006", bold=True)
FONT_CAN_LAM_RO = Font(color="9C5700", bold=True)
FILL_HEADER = PatternFill("solid", start_color="D9E1F2", end_color="D9E1F2")


def clean(value: str) -> str:
    return _ILLEGAL.sub("", value)[:MAX_CELL_CHARS]


def put_text(ws: Worksheet, ref: str, value: str | int | None) -> Cell:
    """Ghi văn bản như **chuỗi thuần**: dữ liệu bắt đầu bằng `= + - @` không bao giờ thành công thức."""
    cell: Cell = ws[ref]
    if value is None:
        return cell
    if isinstance(value, str):
        cell.value = clean(value)
        cell.data_type = "s"
    else:
        cell.value = value
    return cell


def put_formula(ws: Worksheet, ref: str, formula: str) -> Cell:
    """Chỉ gọi với công thức do code tạo, không bao giờ với dữ liệu hồ sơ."""
    cell: Cell = ws[ref]
    cell.value = formula
    cell.data_type = "f"
    return cell


def box(ws: Worksheet, cell_range: str) -> None:
    for row in ws[cell_range]:
        for c in row:
            c.border = BORDER


def slug(name: str, limit: int = 40) -> str:
    """Tên nhà thầu → phần tên file an toàn (ASCII, không dấu, không ký tự đường dẫn)."""
    folded = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    ascii_ = "".join(ch for ch in folded if not unicodedata.combining(ch))
    out = re.sub(r"[^A-Za-z0-9]+", "_", ascii_).strip("_")[:limit].strip("_")
    return out or "NT"


def unique_slugs(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for n in names:
        s = slug(n)
        seen[s] = seen.get(s, 0) + 1
        out.append(s if seen[s] == 1 else f"{s}_{seen[s]}")
    return out


def vn_date(dt: Any) -> str:
    return f"ngày {dt.day:02d} tháng {dt.month:02d} năm {dt.year}"
