"""LamRo_<NT>.xlsx — danh sách tiêu chí CẦN LÀM RÕ của một nhà thầu (BR-13). Không dùng LLM soạn văn bản."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from app.models.enums import AiResult
from app.services.excel import common as c
from app.services.excel.model import BidderReport, PackageReport, Row
from app.services.excel.reasons import describe

SHEET = "Cần làm rõ"
HEADERS = (
    "STT",
    "Mẫu",
    "Tiêu chí",
    "Yêu cầu",
    "Lý do cần làm rõ",
    "Trang liên quan",
    "Nội dung đề nghị làm rõ",
)
FIRST_ROW = 5


def clarification_rows(bidder: BidderReport) -> list[tuple[str, Row]]:
    """Các (mẫu, tiêu chí lá) có `ai_result = CAN_LAM_RO` (BR-13); PENDING chưa kết luận nên không tính."""
    return [
        (form, r)
        for form, rows in _by_form(bidder)
        for r in rows
        if r.is_leaf and r.ai_result is AiResult.CAN_LAM_RO
    ]


def _by_form(bidder: BidderReport) -> list[tuple[str, tuple[Row, ...]]]:
    return [("Mẫu 01", bidder.rows), ("Mẫu 02", bidder.rows02), ("Mẫu 02B", bidder.rows02b)]


def has_clarifications(bidder: BidderReport) -> bool:
    return bool(clarification_rows(bidder))


def build_lamro(package: PackageReport, bidder: BidderReport) -> bytes:
    wb = Workbook()
    ws = wb.active or wb.create_sheet()
    ws.title = SHEET
    ws.merge_cells("A1:G1")
    c.put_text(ws, "A1", "DANH SÁCH ĐỀ NGHỊ LÀM RÕ E-HSDT" + (" (BẢN NHÁP)" if package.is_draft else ""))
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = c.CENTER
    ws.merge_cells("A2:G2")
    c.put_text(ws, "A2", f"Gói thầu: {package.name} ({package.code})")
    ws.merge_cells("A3:G3")
    mst = f" — MST: {bidder.tax_code}" if bidder.tax_code else ""
    c.put_text(ws, "A3", f"Nhà thầu: {bidder.name}{mst}")

    for i, text in enumerate(HEADERS):
        cell = ws.cell(row=FIRST_ROW - 1, column=i + 1)
        c.put_text(ws, cell.coordinate, text)
        cell.font = c.BOLD
        cell.alignment = c.CENTER
        cell.fill = c.FILL_HEADER

    r = FIRST_ROW
    for n, (form, row) in enumerate(clarification_rows(bidder), start=1):
        reasons = [f"{code} — {describe(code)}" for code in row.reason_codes] or ["Cần chuyên viên xem xét"]
        if row.ai_reason:
            reasons.append(row.ai_reason)
        values: tuple[str | int, ...] = (
            n,
            form,
            f"{row.code}. {row.title}",
            row.requirement,
            "\n".join(reasons),
            "\n".join(row.citations),
            "",  # chuyên viên điền
        )
        for i, v in enumerate(values):
            cell = c.put_text(ws, f"{'ABCDEFG'[i]}{r}", v)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if i == 6:
                cell.fill = c.FILL_CAN_LAM_RO
        r += 1
    c.box(ws, f"A{FIRST_ROW - 1}:G{max(r - 1, FIRST_ROW)}")
    for col, width in zip("ABCDEFG", (6, 10, 40, 50, 55, 36, 50), strict=True):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = f"A{FIRST_ROW}"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
