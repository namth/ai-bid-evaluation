"""TASK-017: bố cục Excel Mẫu 01 (TC-22), KẾT LUẬN công thức = code (TC-21), chặn công thức độc hại."""

from __future__ import annotations

import itertools
import shutil
import subprocess
from datetime import datetime
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.models.enums import AiResult, ExpertResult
from app.services.excel import mau01
from app.services.excel.conclusions import auto_conclusion, expert_conclusion
from app.services.excel.model import BidderReport, PackageReport, Row

NOW = datetime(2026, 3, 5, 9, 30)


def _row(code: str, ai: AiResult | None, ex: ExpertResult | None = None, **kw: object) -> Row:
    return Row(code=code, title=f"Tiêu chí {code}", ai_result=ai, expert_result=ex, **kw)  # type: ignore[arg-type]


def _build(rows: list[Row], *, draft: bool = True, name: str = "Công ty A") -> bytes:
    pkg = PackageReport(code="G-01", name="Gói thầu thử", is_draft=draft, generated_at=NOW)
    return mau01.build_mau01(pkg, BidderReport(name=name, tax_code="0101234567", rows=tuple(rows)))


def _ws(data: bytes):  # type: ignore[no-untyped-def]
    return load_workbook(BytesIO(data)).active


def test_bo_cuc_header_hai_tang_o_gop_va_tieu_de() -> None:
    ws = _ws(_build([_row("1", AiResult.DAT)]))
    assert ws.title == "Mẫu số 01"
    assert "(BẢN NHÁP)" in ws["A1"].value
    assert ws["A4"].value.endswith("ngày 05 tháng 03 năm 2026")
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert {"A1:I1", "D6:E6", "F6:G6", "A6:A7", "B6:B7", "H6:H7", "I6:I7"} <= merged
    assert [ws[f"{c}7"].value for c in "DEFG"] == ["Đạt", "Không đạt", "Đạt", "Không đạt"]
    assert ws["D6"].value == "Kết quả tự động (AI)" and ws["F6"].value == "Kết quả chuyên gia"
    assert ws.freeze_panes == "A8"


def test_ban_chinh_thuc_khong_co_nhan_nhap() -> None:
    assert "NHÁP" not in _ws(_build([_row("1", AiResult.DAT)], draft=False))["A1"].value


def test_danh_dau_x_va_gach_theo_ket_qua_va_mau_br14() -> None:
    rows = [
        _row("1", AiResult.DAT, ExpertResult.DAT),
        _row("2", AiResult.KHONG_DAT, ExpertResult.KHONG_DAT),
        _row("3", AiResult.CAN_LAM_RO),
        _row("4", None),
    ]
    ws = _ws(_build(rows))
    got = [[ws[f"{c}{r}"].value for c in "DEFG"] for r in range(8, 12)]
    assert got == [
        ["x", None, "x", None],
        [None, "x", None, "x"],
        ["-", "-", None, None],
        ["-", "-", None, None],
    ]
    assert ws["D8"].fill.start_color.rgb.endswith("C6EFCE")
    assert ws["E9"].fill.start_color.rgb.endswith("FFC7CE")
    assert ws["D10"].fill.start_color.rgb.endswith("FFEB9C")
    assert ws["A8"].border.left.style == "thin"


def test_ket_luan_la_cong_thuc_tren_dung_vung_dong() -> None:
    ws = _ws(_build([_row("1", AiResult.DAT), _row("2", AiResult.DAT)]))
    assert ws["D10"].value == mau01.auto_formula(8, 9)
    assert ws["D11"].value == mau01.expert_formula(8, 9)
    assert ws["D10"].data_type == "f" and ws["D10"].value.startswith('=IF(COUNTIFS(C8:C9,"x",E8:E9,"x")>0')
    assert "D10:G10" in {str(r) for r in ws.merged_cells.ranges}


def test_nhom_khong_tinh_vao_ket_luan_va_in_dam() -> None:
    rows = [
        Row(code="1", title="Nhóm", is_group=True),
        _row("1.1", AiResult.DAT, depth=1),
    ]
    ws = _ws(_build(rows))
    assert ws["A8"].font.bold and all(ws[f"{c}8"].value is None for c in "CDEFG")
    assert ws["B9"].value.startswith("  ")


def test_ly_do_he_thong_co_ma_dien_giai_va_trich_dan() -> None:
    row = _row(
        "1",
        AiResult.CAN_LAM_RO,
        ai_reason="Thiếu hợp đồng",
        reason_codes=("MISSING_DATA", "QUOTE_NOT_FOUND"),
        citations=("ehsdt.pdf — tr. 12",),
        expert_comment="Đã gọi nhà thầu",
    )
    ws = _ws(_build([row]))
    note = ws["H8"].value
    assert "Cần làm rõ" in note and "Không tìm thấy dữ liệu" in note and "ehsdt.pdf — tr. 12" in note
    assert ws["I8"].value == "Đã gọi nhà thầu"


@pytest.mark.parametrize(
    "evil", ['=HYPERLINK("http://x","a")', "+1+1", "-2+3", "@SUM(A1)", "=cmd|' /C calc'!A0"]
)
def test_chan_cong_thuc_doc_hai_trong_du_lieu(evil: str) -> None:
    row = _row("1", AiResult.CAN_LAM_RO, ai_reason=evil, expert_comment=evil, requirement=evil)
    data = _build([row], name=evil)
    ws = _ws(data)
    for ref in ("A3", "B8", "H8", "I8"):
        assert ws[ref].data_type != "f", ref
    # Chỉ ô KẾT LUẬN do code tạo mới là công thức
    formulas = [c.coordinate for r in ws.iter_rows() for c in r if c.data_type == "f"]
    assert formulas == ["D9", "D10"]


def test_ky_tu_dieu_khien_khong_lam_hong_file() -> None:
    ws = _ws(_build([_row("1", AiResult.DAT, ai_reason="a\x00b\x07c")]))
    assert ws["H8"].value == "abc"


def test_khong_co_dong_nao_van_ra_file_hop_le() -> None:
    ws = _ws(_build([]))
    assert ws["D9"].data_type == "f"


# ---- TC-21: ô KẾT LUẬN trên sheet phải bằng kết luận tính bằng code ----

AI = [AiResult.DAT, AiResult.KHONG_DAT, AiResult.CAN_LAM_RO, None]
EX = [None, ExpertResult.DAT, ExpertResult.KHONG_DAT]


def _combos() -> list[list[Row]]:
    out: list[list[Row]] = []
    for ai1, ai2, ex1, ex2, m2 in itertools.product(AI, AI, EX, EX, [True, False]):
        out.append(
            [_row("1", ai1, ex1), _row("2", ai2, ex2, mandatory=m2), Row(code="G", title="g", is_group=True)]
        )
    return out


def _replica(ws, first: int, last: int) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    """Diễn giải lại đúng công thức của hai ô KẾT LUẬN trên các dấu x/- thực sự ghi trong sheet."""
    cell = lambda col, r: ws[f"{col}{r}"].value  # noqa: E731
    rng = range(first, last + 1)
    bad = sum(1 for r in rng if cell("C", r) == "x" and cell("E", r) == "x")
    unclear = sum(1 for r in rng if cell("D", r) == "-")
    ex_bad = sum(1 for r in rng if cell("C", r) == "x" and cell("G", r) == "x")
    auto = "KHÔNG ĐẠT" if bad else ("CẦN LÀM RÕ" if unclear else "ĐẠT")
    return auto, ("KHÔNG ĐẠT" if ex_bad else "ĐẠT")


def test_tc21_dau_x_tren_sheet_cho_cung_ket_luan_voi_code() -> None:
    for rows in _combos():
        ws = _ws(_build(rows))
        last = 7 + len(rows)
        assert _replica(ws, 8, last) == (auto_conclusion(rows), expert_conclusion(rows)), rows


@pytest.mark.skipif(shutil.which("soffice") is None, reason="cần LibreOffice (soffice) để tính lại công thức")
def test_tc21_libreoffice_tinh_lai_cong_thuc(tmp_path: Path) -> None:
    rows = [_row("1", AiResult.DAT, ExpertResult.DAT), _row("2", AiResult.KHONG_DAT, ExpertResult.KHONG_DAT)]
    src = tmp_path / "in" / "a.xlsx"
    src.parent.mkdir()
    src.write_bytes(_build(rows))
    out = tmp_path / "out"
    subprocess.run(  # noqa: S603
        ["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(out), str(src)],  # noqa: S607
        check=True,
        timeout=120,
    )
    ws = load_workbook(out / "a.xlsx", data_only=True).active
    assert ws["D10"].value == auto_conclusion(rows) == "KHÔNG ĐẠT"
    assert ws["D11"].value == expert_conclusion(rows) == "KHÔNG ĐẠT"
