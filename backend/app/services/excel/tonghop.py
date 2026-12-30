"""TongHop.xlsx (BR-13, BR-17): một dòng mỗi nhà thầu, số liệu bằng công thức khớp `services/summary.py`.

Sheet "ChiTiet" liệt kê KQ cuối từng tiêu chí lá; sheet "TongHop" đếm bằng `COUNTIFS` sang đó, cột
"Hợp lệ & đáp ứng" = `IF(AND(KẾT LUẬN các mẫu = "ĐẠT"))`, xếp hạng giá bằng `COUNTIFS(...,"<"&giá)+1`,
dòng cuối `MIN`/`AVERAGE` trên cột "Giá xét" (chỉ nhà thầu đáp ứng). Dữ liệu hồ sơ luôn ghi dạng chuỗi.
"""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.services.excel import common as c
from app.services.excel.model import PackageReport
from app.services.summary import PackageSummary, final_result, rows_by_form, summarize

SHEET = "TongHop"
DETAIL = "ChiTiet"
HEADER_ROW = 4
FIRST_ROW = 5
FORM_LABEL = {"MAU_01": "Mẫu 01", "MAU_02": "Mẫu 02", "MAU_02B": "Mẫu 02B"}
NUMBER_FORMAT = "#,##0"


def _detail(wb: Workbook, report: PackageReport, summary: PackageSummary) -> int:
    """Ghi sheet ChiTiet; trả dòng dữ liệu cuối (≥ 2 để vùng công thức luôn hợp lệ)."""
    ws = wb.create_sheet(DETAIL)
    for col, text in enumerate(("STT NT", "Nhà thầu", "Mẫu", "Mã", "Tiêu chí", "KQ cuối"), start=1):
        cell = c.put_text(ws, f"{get_column_letter(col)}1", text)
        cell.font = c.BOLD
        cell.fill = c.FILL_HEADER
    r = 2
    for i, b in enumerate(report.bidders, start=1):
        by_form = rows_by_form(b)
        for form in summary.forms:
            for row in by_form[form]:
                if not row.is_leaf:
                    continue
                c.put_text(ws, f"A{r}", i)
                c.put_text(ws, f"B{r}", b.name)
                c.put_text(ws, f"C{r}", FORM_LABEL[form])
                c.put_text(ws, f"D{r}", row.code)
                c.put_text(ws, f"E{r}", row.title)
                c.put_text(ws, f"F{r}", final_result(row))
                r += 1
    last = max(r - 1, 2)
    c.box(ws, f"A1:F{last}")
    for letter, width in zip("ABCDEF", (8, 36, 10, 10, 60, 14), strict=True):
        ws.column_dimensions[letter].width = width
    return last


def build_tonghop(report: PackageReport, summary: PackageSummary | None = None) -> bytes:
    summary = summary or summarize(report)
    wb = Workbook()
    ws = wb.active or wb.create_sheet()
    ws.title = SHEET
    detail_last = _detail(wb, report, summary)

    forms = summary.forms
    # Cột: A STT | B Nhà thầu | C MST | D Giá | KẾT LUẬN từng mẫu | Không đạt | Cần làm rõ
    #       | Đáp ứng | Xếp hạng | Giá xét
    form_cols = [get_column_letter(5 + k) for k in range(len(forms))]
    nxt = 5 + len(forms)
    col_fail, col_unclear, col_ok, col_rank, col_eff = (get_column_letter(nxt + k) for k in range(5))
    last_col = col_eff

    title = "BẢNG TỔNG HỢP KẾT QUẢ ĐÁNH GIÁ E-HSDT" + (" (BẢN NHÁP)" if report.is_draft else "")
    ws.merge_cells(f"A1:{last_col}1")
    c.put_text(ws, "A1", title)
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = c.CENTER
    ws.merge_cells(f"A2:{last_col}2")
    c.put_text(ws, "A2", f"Gói thầu: {report.name} ({report.code}) — {c.vn_date(report.generated_at)}")

    headers = ["STT", "Nhà thầu", "MST", "Giá dự thầu (đồng)"]
    headers += [f"KẾT LUẬN {FORM_LABEL[f]}" for f in forms]
    headers += ["Số tiêu chí Không đạt", "Số tiêu chí Cần làm rõ", "Hợp lệ & đáp ứng"]
    headers += ["Xếp hạng giá", "Giá xét"]
    for k, text in enumerate(headers, start=1):
        cell = c.put_text(ws, f"{get_column_letter(k)}{HEADER_ROW}", text)
        cell.font = c.BOLD
        cell.alignment = c.CENTER
        cell.fill = c.FILL_HEADER

    n = len(summary.bidders)
    last = FIRST_ROW + max(n, 1) - 1
    detail_a = f"{DETAIL}!$A$2:$A${detail_last}"
    detail_f = f"{DETAIL}!$F$2:$F${detail_last}"
    ok_rng = f"${col_ok}${FIRST_ROW}:${col_ok}${last}"
    price_rng = f"$D${FIRST_ROW}:$D${last}"
    for pos, s in enumerate(summary.bidders):
        r = FIRST_ROW + pos
        c.put_text(ws, f"A{r}", s.index)
        c.put_text(ws, f"B{r}", s.name)
        c.put_text(ws, f"C{r}", s.tax_code or "")
        if s.bid_price_vnd is not None:
            c.put_text(ws, f"D{r}", s.bid_price_vnd).number_format = NUMBER_FORMAT
        for form, col in zip(forms, form_cols, strict=True):
            c.put_text(ws, f"{col}{r}", s.conclusions[form])
        c.put_formula(ws, f"{col_fail}{r}", f'=COUNTIFS({detail_a},A{r},{detail_f},"KHÔNG ĐẠT")')
        c.put_formula(ws, f"{col_unclear}{r}", f'=COUNTIFS({detail_a},A{r},{detail_f},"CẦN LÀM RÕ")')
        if forms:
            conds = ",".join(f'{col}{r}="ĐẠT"' for col in form_cols)
            c.put_formula(ws, f"{col_ok}{r}", f'=IF(AND({conds}),"ĐẠT","KHÔNG ĐẠT")')
        else:
            c.put_text(ws, f"{col_ok}{r}", "KHÔNG ĐẠT")
        c.put_formula(
            ws,
            f"{col_rank}{r}",
            f'=IF(AND({col_ok}{r}="ĐẠT",ISNUMBER(D{r})),COUNTIFS({ok_rng},"ĐẠT",{price_rng},"<"&D{r})+1,"")',
        )
        c.put_formula(ws, f"{col_eff}{r}", f'=IF(AND({col_ok}{r}="ĐẠT",ISNUMBER(D{r})),D{r},"")')
        ws[f"{col_eff}{r}"].number_format = NUMBER_FORMAT
    c.box(ws, f"A{HEADER_ROW}:{last_col}{last}")

    eff = f"{col_eff}{FIRST_ROW}:{col_eff}{last}"
    stats = (("Giá thấp nhất (đáp ứng)", "MIN"), ("Giá trung bình (đáp ứng)", "AVERAGE"))
    for k, (label, fn) in enumerate(stats):
        r = last + 2 + k
        ws.merge_cells(f"A{r}:C{r}")
        c.put_text(ws, f"A{r}", label).font = c.BOLD
        c.put_formula(ws, f"D{r}", f'=IF(COUNT({eff})=0,"",ROUND({fn}({eff}),0))')
        ws[f"D{r}"].number_format = NUMBER_FORMAT

    widths = [6, 36, 14, 20] + [16] * len(forms) + [14, 14, 16, 12, 18]
    for k, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(k)].width = width
    ws.freeze_panes = f"C{FIRST_ROW}"
    ws.page_setup.orientation = "landscape"
    wb.active = 0
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


__all__ = ["DETAIL", "FIRST_ROW", "HEADER_ROW", "SHEET", "build_tonghop"]
