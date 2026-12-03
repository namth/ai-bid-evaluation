"""Excel Mẫu số 02 (năng lực, kinh nghiệm): bảng tiêu chí + bảng hợp đồng tương tự (BR-13, DEC-073)."""

from __future__ import annotations

import re
from io import BytesIO

from openpyxl.worksheet.worksheet import Worksheet

from app.services.excel import common as c
from app.services.excel.mau01 import LAST_COL, render_form
from app.services.excel.model import BidderReport, PackageReport, Row
from app.services.numbers import NumberUnparseable, parse_vn_number

SHEET = "Mẫu số 02"
_KEY = re.compile(r"^hd(\d{1,2})_(ten|ben_giao|nam|gia_tri)$")
MONEY_FMT = "#,##0"
MAX_CONTRACTS = 30


def contracts_of(rows: tuple[Row, ...]) -> list[dict[str, str]]:
    """Gom các trường `hd<N>_<ten|ben_giao|nam|gia_tri>` đã trích thành danh sách hợp đồng theo N tăng dần."""
    by_n: dict[int, dict[str, str]] = {}
    for row in rows:
        for key, value in row.fields:
            m = _KEY.match(key)
            if m and value.strip():
                by_n.setdefault(int(m.group(1)), {}).setdefault(m.group(2), value.strip())
    return [by_n[n] for n in sorted(by_n)][:MAX_CONTRACTS]


def _money(value: str) -> int | None:
    try:
        d = parse_vn_number(value)
    except NumberUnparseable:
        return None
    return int(d) if d == d.to_integral_value() else None


def _contract_table(ws: Worksheet, start: int, contracts: list[dict[str, str]]) -> None:
    ws.merge_cells(f"A{start}:{LAST_COL}{start}")
    c.put_text(ws, f"A{start}", "BẢNG HỢP ĐỒNG TƯƠNG TỰ (trích từ E-HSDT)").font = c.BOLD
    head = start + 1
    for col, text in zip(
        "ABCDE", ("STT", "Tên hợp đồng", "Chủ đầu tư / bên giao", "Năm", "Giá trị (đồng)"), strict=True
    ):
        cell = c.put_text(ws, f"{col}{head}", text)
        cell.font = c.BOLD
        cell.alignment = c.CENTER
        cell.fill = c.FILL_HEADER
    first = head + 1
    for i, ct in enumerate(contracts):
        r = first + i
        c.put_text(ws, f"A{r}", str(i + 1)).alignment = c.CENTER
        c.put_text(ws, f"B{r}", ct.get("ten", "")).alignment = c.WRAP
        c.put_text(ws, f"C{r}", ct.get("ben_giao", "")).alignment = c.WRAP
        c.put_text(ws, f"D{r}", ct.get("nam", "")).alignment = c.CENTER
        raw = ct.get("gia_tri", "")
        val = _money(raw) if raw else None
        cell = c.put_text(
            ws, f"E{r}", val if val is not None else raw
        )  # không đọc được → giữ chuỗi, SUM bỏ qua
        cell.alignment = c.CENTER if val is None else c.WRAP
        if val is not None:
            cell.number_format = MONEY_FMT
    last = max(first + len(contracts) - 1, first)
    total = last + 1
    ws.merge_cells(f"A{total}:D{total}")
    c.put_text(ws, f"A{total}", "Tổng giá trị").font = c.BOLD
    cell = c.put_formula(ws, f"E{total}", f"=SUM(E{first}:E{last})")
    cell.font = c.BOLD
    cell.number_format = MONEY_FMT
    c.box(ws, f"A{head}:E{total}")


def build_mau02(package: PackageReport, bidder: BidderReport) -> bytes:
    wb, ws, nxt = render_form(
        package,
        bidder,
        bidder.rows02,
        sheet=SHEET,
        heading="BẢNG ĐÁNH GIÁ NĂNG LỰC VÀ KINH NGHIỆM — MẪU SỐ 02",
    )
    _contract_table(ws, nxt, contracts_of(bidder.rows02))
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


__all__ = ["SHEET", "build_mau02", "contracts_of"]
