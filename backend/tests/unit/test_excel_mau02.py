"""TASK-022: Excel Mẫu 02 — bố cục, bảng hợp đồng tương tự, tổng `=SUM()` (TC-21, TC-22)."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook

from app.models.enums import AiResult
from app.services.excel import mau02
from app.services.excel.bundle import build_zip
from app.services.excel.model import BidderReport, PackageReport, Row

NOW = datetime(2026, 3, 5, 9, 30)
FIELDS = (
    ("hd1_ten", "Cung cấp thiết bị A"),
    ("hd1_ben_giao", "Sở X"),
    ("hd1_nam", "2023"),
    ("hd1_gia_tri", "8.000.000.000 đồng"),
    ("hd2_ten", "Cung cấp thiết bị B"),
    ("hd2_gia_tri", "2 tỷ 500 triệu"),
    ("hd3_ten", "=HYPERLINK(1)"),
    ("hd3_gia_tri", "không rõ"),
    ("khac", "bỏ qua"),
)


def _bidder(rows02: tuple[Row, ...]) -> BidderReport:
    return BidderReport(name="Công ty A", tax_code="0101234567", rows02=rows02)


def _pkg(b: BidderReport) -> PackageReport:
    return PackageReport(code="G-01", name="Gói", is_draft=True, generated_at=NOW, bidders=(b,))


def _row() -> Row:
    return Row(code="2.1", title="Hợp đồng tương tự", ai_result=AiResult.DAT, fields=FIELDS)


def _ws(b: BidderReport):  # type: ignore[no-untyped-def]
    return load_workbook(BytesIO(mau02.build_mau02(_pkg(b), b))).active


def test_gom_hop_dong_theo_so_thu_tu() -> None:
    got = mau02.contracts_of((_row(),))
    assert [c.get("ten") for c in got] == ["Cung cấp thiết bị A", "Cung cấp thiết bị B", "=HYPERLINK(1)"]
    assert got[0]["gia_tri"] == "8.000.000.000 đồng"


def test_bo_cuc_sheet_va_bang_hop_dong_co_sum() -> None:
    ws = _ws(_bidder((_row(),)))
    assert ws.title == "Mẫu số 02" and "MẪU SỐ 02" in ws["A1"].value
    cells = {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}
    head = next(k for k, v in cells.items() if v == "Giá trị (đồng)")
    r = int(head[1:])
    assert ws[f"E{r + 1}"].value == 8_000_000_000 and ws[f"E{r + 1}"].number_format == "#,##0"
    assert ws[f"E{r + 2}"].value == 2_500_000_000
    assert ws[f"E{r + 3}"].value == "không rõ"  # không đọc được → giữ chuỗi
    assert ws[f"E{r + 4}"].value == f"=SUM(E{r + 1}:E{r + 3})"


def test_ten_hop_dong_bat_dau_bang_dau_bang_khong_thanh_cong_thuc() -> None:
    ws = _ws(_bidder((_row(),)))
    cell = next(c for row in ws.iter_rows() for c in row if c.value == "=HYPERLINK(1)")
    assert cell.data_type == "s"


def test_khong_co_hop_dong_van_dung_duoc_bang_rong() -> None:
    ws = _ws(_bidder((Row(code="1", title="x", ai_result=AiResult.DAT),)))
    assert any(
        isinstance(c.value, str) and c.value.startswith("=SUM(") for row in ws.iter_rows() for c in row
    )


def test_zip_chi_co_mau02_khi_co_tieu_chi_mau02() -> None:
    with ZipFile(BytesIO(build_zip(_pkg(_bidder((_row(),)))))) as zf:
        assert "Mau02_Cong_ty_A.xlsx" in zf.namelist()
    with ZipFile(BytesIO(build_zip(_pkg(_bidder(()))))) as zf:
        assert "Mau02_Cong_ty_A.xlsx" not in zf.namelist()
