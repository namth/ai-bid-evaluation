"""Excel Mẫu số 01 của một nhà thầu (BR-13, BR-14): header 2 tầng, x/-, KẾT LUẬN = công thức."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.worksheet import Worksheet

from app.models.enums import AiResult, ExpertResult
from app.services.excel import common as c
from app.services.excel.model import BidderReport, PackageReport, Row
from app.services.excel.reasons import describe

SHEET = "Mẫu số 01"
FIRST_ROW = 8  # dòng dữ liệu đầu tiên; header chiếm dòng 6–7
LAST_COL = "I"
# Cột: A mã | B yêu cầu | C bắt buộc | D,E KQ tự động Đạt/Không đạt | F,G KQ chuyên gia | H lý do | I nhận xét
COL_MANDATORY, COL_AI_DAT, COL_AI_KHONG, COL_EX_DAT, COL_EX_KHONG = "C", "D", "E", "F", "G"
MARK = "x"
DASH = "-"


def auto_formula(first: int, last: int) -> str:
    """BR-11 KQ tự động: có tiêu chí bắt buộc bị đánh x ở Không đạt → KHÔNG ĐẠT; còn dấu '-' → CẦN LÀM RÕ."""
    m, d, k = (f"{col}{first}:{col}{last}" for col in (COL_MANDATORY, COL_AI_DAT, COL_AI_KHONG))
    unclear = f'IF(COUNTIF({d},"{DASH}")>0,"CẦN LÀM RÕ","ĐẠT")'
    return f'=IF(COUNTIFS({m},"{MARK}",{k},"{MARK}")>0,"KHÔNG ĐẠT",{unclear})'


def expert_formula(first: int, last: int) -> str:
    m, k = (f"{col}{first}:{col}{last}" for col in (COL_MANDATORY, COL_EX_KHONG))
    return f'=IF(COUNTIFS({m},"{MARK}",{k},"{MARK}")>0,"KHÔNG ĐẠT","ĐẠT")'


def _style_mark(cell: Cell, kind: str) -> None:
    fills = {"DAT": c.FILL_DAT, "KHONG_DAT": c.FILL_KHONG_DAT, "CLR": c.FILL_CAN_LAM_RO}
    fonts = {"DAT": c.FONT_DAT, "KHONG_DAT": c.FONT_KHONG_DAT, "CLR": c.FONT_CAN_LAM_RO}
    cell.fill = fills[kind]
    cell.font = fonts[kind]
    cell.alignment = c.CENTER


def _system_note(row: Row) -> str:
    parts: list[str] = []
    if row.ai_result in (None, AiResult.PENDING, AiResult.CAN_LAM_RO):
        parts.append("Cần làm rõ")
        parts += [f"- {describe(code)}" for code in row.reason_codes]
    if row.ai_reason:
        parts.append(row.ai_reason)
    parts += [f"[{ref}]" for ref in row.citations]
    return "\n".join(parts)


def _write_row(ws: Worksheet, r: int, row: Row) -> None:
    indent = "  " * row.depth
    c.put_text(ws, f"A{r}", row.code)
    body = row.title if not row.requirement else f"{row.title}\n{row.requirement}"
    c.put_text(ws, f"B{r}", indent + body)
    for col in "ABCDEFGHI":
        ws[f"{col}{r}"].alignment = c.WRAP
    if row.is_group:
        for col in "ABCDEFGHI":
            ws[f"{col}{r}"].font = c.BOLD
        return
    if row.mandatory:
        c.put_text(ws, f"{COL_MANDATORY}{r}", MARK).alignment = c.CENTER
    match row.ai_result:
        case AiResult.DAT:
            _style_mark(c.put_text(ws, f"{COL_AI_DAT}{r}", MARK), "DAT")
        case AiResult.KHONG_DAT:
            _style_mark(c.put_text(ws, f"{COL_AI_KHONG}{r}", MARK), "KHONG_DAT")
        case _:  # CAN_LAM_RO, PENDING hoặc chưa có đánh giá
            for col in (COL_AI_DAT, COL_AI_KHONG):
                _style_mark(c.put_text(ws, f"{col}{r}", DASH), "CLR")
    match row.expert_result:
        case ExpertResult.DAT:
            _style_mark(c.put_text(ws, f"{COL_EX_DAT}{r}", MARK), "DAT")
        case ExpertResult.KHONG_DAT:
            _style_mark(c.put_text(ws, f"{COL_EX_KHONG}{r}", MARK), "KHONG_DAT")
        case _:
            pass
    c.put_text(ws, f"H{r}", _system_note(row)).alignment = c.WRAP
    c.put_text(ws, f"I{r}", row.expert_comment or "").alignment = c.WRAP


def _conclusion(ws: Worksheet, r: int, label: str, formula: str, *, with_clr: bool) -> None:
    ws.merge_cells(f"A{r}:C{r}")
    c.put_text(ws, f"A{r}", label).font = c.BOLD
    ws.merge_cells(f"D{r}:G{r}")
    cell = c.put_formula(ws, f"D{r}", formula)
    cell.font = c.BOLD
    cell.alignment = c.CENTER
    ref = f"D{r}:G{r}"
    rules = [
        ("ĐẠT", c.FILL_DAT, c.FONT_DAT),
        ("KHÔNG ĐẠT", c.FILL_KHONG_DAT, c.FONT_KHONG_DAT),
    ]
    if with_clr:
        rules.append(("CẦN LÀM RÕ", c.FILL_CAN_LAM_RO, c.FONT_CAN_LAM_RO))
    for text, fill, font in rules:
        ws.conditional_formatting.add(
            ref,
            FormulaRule(formula=[f'$D${r}="{text}"'], fill=fill, font=font, stopIfTrue=True),  # type: ignore[no-untyped-call]
        )
    c.box(ws, f"A{r}:{LAST_COL}{r}")


def render_form(
    package: PackageReport,
    bidder: BidderReport,
    rows: tuple[Row, ...],
    *,
    sheet: str,
    heading: str,
) -> tuple[Workbook, Worksheet, int]:
    """Dựng bảng tiêu chí dùng chung cho Mẫu 01/02; trả (workbook, sheet, dòng trống đầu tiên bên dưới)."""
    wb = Workbook()
    ws = wb.active or wb.create_sheet()
    ws.title = sheet

    title = heading + (" (BẢN NHÁP)" if package.is_draft else "")
    ws.merge_cells(f"A1:{LAST_COL}1")
    c.put_text(ws, "A1", title)
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = c.CENTER
    ws.row_dimensions[1].height = 28

    ws.merge_cells(f"A2:{LAST_COL}2")
    c.put_text(ws, "A2", f"Gói thầu: {package.name} ({package.code})")
    ws.merge_cells(f"A3:{LAST_COL}3")
    mst = f" — MST: {bidder.tax_code}" if bidder.tax_code else ""
    c.put_text(ws, "A3", f"Nhà thầu: {bidder.name}{mst}")
    ws.merge_cells(f"A4:{LAST_COL}4")
    c.put_text(ws, "A4", f"Số: ……/…… — Hà Nội, {c.vn_date(package.generated_at)}")
    ws["A4"].alignment = Alignment(horizontal="right")

    # Header 2 tầng (dòng 6–7)
    for rng, text in (
        ("A6:A7", "STT"),
        ("B6:B7", "Nội dung yêu cầu"),
        ("C6:C7", "Bắt buộc"),
        ("D6:E6", "Kết quả tự động (AI)"),
        ("F6:G6", "Kết quả chuyên gia"),
        ("H6:H7", "Lý do / Trích dẫn hệ thống"),
        ("I6:I7", "Nhận xét chuyên gia"),
    ):
        ws.merge_cells(rng)
        c.put_text(ws, rng.split(":")[0], text)
    for ref, text in (("D7", "Đạt"), ("E7", "Không đạt"), ("F7", "Đạt"), ("G7", "Không đạt")):
        c.put_text(ws, ref, text)
    for row in ws[f"A6:{LAST_COL}7"]:
        for cell in row:
            cell.font = c.BOLD
            cell.alignment = c.CENTER
            cell.fill = c.FILL_HEADER
    c.box(ws, f"A6:{LAST_COL}7")

    r = FIRST_ROW
    for row in rows:
        _write_row(ws, r, row)
        r += 1
    last = max(r - 1, FIRST_ROW)
    if rows:
        c.box(ws, f"A{FIRST_ROW}:{LAST_COL}{last}")
    else:
        r = FIRST_ROW + 1  # giữ một dòng trống để công thức có vùng hợp lệ
    _conclusion(ws, r, "KẾT LUẬN (tự động)", auto_formula(FIRST_ROW, last), with_clr=True)
    _conclusion(ws, r + 1, "KẾT LUẬN (chuyên gia)", expert_formula(FIRST_ROW, last), with_clr=False)

    for col, width in zip("ABCDEFGHI", (8, 52, 10, 10, 12, 10, 12, 48, 36), strict=True):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = f"A{FIRST_ROW}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    return wb, ws, r + 3


def build_mau01(package: PackageReport, bidder: BidderReport) -> bytes:
    wb, _, _ = render_form(
        package, bidder, bidder.rows, sheet=SHEET, heading="BẢNG ĐÁNH GIÁ E-HSDT — MẪU SỐ 01"
    )
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


__all__ = ["FIRST_ROW", "LAST_COL", "SHEET", "auto_formula", "build_mau01", "expert_formula", "render_form"]
