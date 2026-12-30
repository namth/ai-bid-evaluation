"""TASK-026: tổng hợp so sánh (BR-17) + TongHop.xlsx (BR-13) — code và công thức cho cùng kết quả (TC-23)."""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from app.models.enums import AiResult, ExpertResult
from app.services.excel.bundle import build_zip
from app.services.excel.model import BidderReport, PackageReport, Row
from app.services.excel.tonghop import DETAIL, FIRST_ROW, SHEET, build_tonghop
from app.services.summary import extracted_price, summarize

NOW = datetime(2026, 3, 5, 9, 30)


def _leaf(
    code: str,
    ai: AiResult = AiResult.DAT,
    ex: ExpertResult | None = None,
    price: str | None = None,
) -> Row:
    fields = (("gia_du_thau", price),) if price is not None else ()
    return Row(code=code, title=f"TC {code}", depth=1, ai_result=ai, expert_result=ex, fields=fields)


def _bidder(
    name: str, price: str | None, *, fail02: bool = False, unclear: bool = False, fail01: bool = False
) -> BidderReport:
    rows = (
        Row(code="1", title="Nhóm", is_group=True),
        _leaf("1.1", price=price),
        _leaf(
            "1.2",
            AiResult.CAN_LAM_RO if unclear else AiResult.DAT,
            ExpertResult.KHONG_DAT if fail01 else None,
        ),
    )
    rows02 = (_leaf("2.1", AiResult.KHONG_DAT if fail02 else AiResult.DAT),)
    if fail02:
        rows02 = (_leaf("2.1", AiResult.KHONG_DAT, ExpertResult.KHONG_DAT),)
    return BidderReport(name=name, tax_code=None, rows=rows, rows02=rows02)


def _report(*, draft: bool = True) -> PackageReport:
    bidders = (
        _bidder("Công ty A", "1.200.000.000", unclear=True),
        _bidder("Công ty B", "900.000.000 đồng"),
        _bidder("Công ty C", "800.000.000", fail02=True),  # rẻ nhất nhưng không đáp ứng
        _bidder("Công ty D", "1 tỷ 500 triệu"),
    )
    return PackageReport(code="G-01", name="Gói", is_draft=draft, generated_at=NOW, bidders=bidders)


def test_tc23_xep_hang_chi_nha_thau_dap_ung_theo_gia() -> None:
    s = summarize(_report())
    assert s.forms == ("MAU_01", "MAU_02")
    assert [(b.name, b.price_rank) for b in s.bidders] == [
        ("Công ty B", 1),
        ("Công ty A", 2),
        ("Công ty D", 3),
        ("Công ty C", None),
    ]
    c = s.bidders[-1]
    assert c.responsive is False and c.conclusions == {"MAU_01": "ĐẠT", "MAU_02": "KHÔNG ĐẠT"}
    a = s.bidders[1]
    assert a.unclear_count == 1 and a.fail_count == 0 and a.bid_price_vnd == 1_200_000_000
    assert c.fail_count == 1
    assert s.min_price_vnd == 900_000_000
    assert s.avg_price_vnd == 1_200_000_000  # (0,9 + 1,2 + 1,5) tỷ / 3


def test_gia_khong_doc_duoc_hoac_thieu_khong_xep_hang() -> None:
    assert extracted_price(_bidder("X", "khoảng một tỷ")) is None
    assert extracted_price(_bidder("X", None)) is None
    assert extracted_price(_bidder("X", "1.000.000,5")) == 1_000_001  # ROUND_HALF_UP
    report = PackageReport(
        code="G", name="G", is_draft=False, generated_at=NOW, bidders=(_bidder("X", None),)
    )
    s = summarize(report)
    assert s.bidders[0].responsive is True and s.bidders[0].price_rank is None
    assert s.min_price_vnd is None and s.avg_price_vnd is None


def test_ket_luan_chuyen_gia_khong_dat_mau01_la_khong_dap_ung() -> None:
    report = PackageReport(
        code="G", name="G", is_draft=False, generated_at=NOW, bidders=(_bidder("X", "1", fail01=True),)
    )
    b = summarize(report).bidders[0]
    assert b.responsive is False and b.price_rank is None and b.fail_count == 1


def _sheets(data: bytes):  # type: ignore[no-untyped-def]
    wb = load_workbook(BytesIO(data))
    return wb[SHEET], wb[DETAIL]


def test_tonghop_co_cong_thuc_va_thu_tu_theo_xep_hang() -> None:
    report = _report()
    ws, detail = _sheets(build_tonghop(report))
    assert "(BẢN NHÁP)" in ws["A1"].value
    names = [ws[f"B{r}"].value for r in range(FIRST_ROW, FIRST_ROW + 4)]
    assert names == ["Công ty B", "Công ty A", "Công ty D", "Công ty C"]
    # A STT, B tên, C MST, D giá, E/F KẾT LUẬN 01/02, G Không đạt, H Cần làm rõ, I đáp ứng, J hạng, K giá xét
    r = FIRST_ROW
    assert ws[f"D{r}"].value == 900_000_000 and ws[f"D{r}"].number_format == "#,##0"
    assert ws[f"E{r}"].value == "ĐẠT" and ws[f"F{r}"].value == "ĐẠT"
    for col in "GHIJK":
        assert str(ws[f"{col}{r}"].value).startswith("="), col
    assert ws[f"G{r}"].value.startswith(f"=COUNTIFS({DETAIL}!$A$2:")
    assert ws[f"I{r}"].value == f'=IF(AND(E{r}="ĐẠT",F{r}="ĐẠT"),"ĐẠT","KHÔNG ĐẠT")'
    assert 'COUNTIFS($I$5:$I$8,"ĐẠT",$D$5:$D$8,"<"&D5)+1' in ws[f"J{r}"].value
    assert ws["D10"].value == '=IF(COUNT(K5:K8)=0,"",ROUND(MIN(K5:K8),0))'
    assert "AVERAGE(K5:K8)" in ws["D11"].value
    # ChiTiet: 3 lá × 4 nhà thầu, KQ cuối khớp bộ đếm của code
    leaves = [(detail[f"A{i}"].value, detail[f"F{i}"].value) for i in range(2, detail.max_row + 1)]
    assert len(leaves) == 12
    s = summarize(report)
    for b in s.bidders:
        mine = [v for idx, v in leaves if idx == b.index]
        assert mine.count("KHÔNG ĐẠT") == b.fail_count and mine.count("CẦN LÀM RÕ") == b.unclear_count


def test_ten_nha_thau_dang_cong_thuc_ghi_thanh_chuoi() -> None:
    b = _bidder("=HYPERLINK(1)", "1")
    report = PackageReport(code="G", name="G", is_draft=False, generated_at=NOW, bidders=(b,))
    ws, detail = _sheets(build_tonghop(report))
    assert ws[f"B{FIRST_ROW}"].data_type == "s" and detail["B2"].data_type == "s"
    assert "(BẢN NHÁP)" not in ws["A1"].value


def test_zip_luon_co_tonghop() -> None:
    with ZipFile(BytesIO(build_zip(_report()))) as zf:
        assert "TongHop.xlsx" in zf.namelist()


@pytest.mark.skipif(shutil.which("soffice") is None, reason="cần LibreOffice (soffice) để tính lại công thức")
def test_tc23_libreoffice_tinh_lai_khop_code(tmp_path: Path) -> None:
    report = _report()
    src = tmp_path / "in" / "t.xlsx"
    src.parent.mkdir()
    src.write_bytes(build_tonghop(report))
    out = tmp_path / "out"
    subprocess.run(  # noqa: S603
        ["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(out), str(src)],  # noqa: S607
        check=True,
        timeout=120,
    )
    ws = load_workbook(out / "t.xlsx", data_only=True)[SHEET]
    s = summarize(report)
    for pos, b in enumerate(s.bidders):
        r = FIRST_ROW + pos
        assert ws[f"G{r}"].value == b.fail_count
        assert ws[f"H{r}"].value == b.unclear_count
        assert ws[f"I{r}"].value == ("ĐẠT" if b.responsive else "KHÔNG ĐẠT")
        assert (ws[f"J{r}"].value or None) == b.price_rank
    assert ws["D10"].value == s.min_price_vnd
    assert ws["D11"].value == s.avg_price_vnd
