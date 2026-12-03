"""TASK-024: Excel Mẫu 02B — bảng nhân sự + quá trình công tác mỗi vị trí, PII nguyên văn (TC-22 phần 02B).

Dữ liệu nhân sự là dữ liệu sinh (không phải người thật).
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook

from app.models.enums import AiResult
from app.services.excel import mau02b
from app.services.excel.bundle import build_zip
from app.services.excel.lamro import clarification_rows
from app.services.excel.model import BidderReport, PackageReport, Row

NOW = datetime(2026, 3, 5, 9, 30)
CCCD = "001090000123"  # số 0 đầu phải giữ nguyên
FIELDS = (
    ("so_nam_kn_yc", "5"),
    ("ns1_ho_ten", "Nguyễn Văn Thử"),
    ("ns1_cccd", CCCD),
    ("ns1_trinh_do", "Kỹ sư CNTT"),
    ("ns1_chung_chi", "PMP"),
    ("ns1_so_nam_kn", "7"),
    ("ns1_sdt", "0900000001"),
    ("ns1_email", "thu@example.test"),
    ("ns1_ct2_thoi_gian", "2020–nay"),
    ("ns1_ct2_don_vi", "Công ty B"),
    ("ns1_ct2_vi_tri", "Trưởng nhóm"),
    ("ns1_ct1_thoi_gian", "2015–2020"),
    ("ns1_ct1_don_vi", "=HYPERLINK(1)"),
    ("ns2_ho_ten", "Trần Thị Mẫu"),
    ("ns2_ct1_don_vi", "Công ty C"),
    ("ns1_khac", "bỏ qua"),
)


def _rows(result: AiResult = AiResult.DAT) -> tuple[Row, ...]:
    return (
        Row(code="1", title="Nhân sự chủ chốt", is_group=True),
        Row(code="1.1", title="Chủ nhiệm dự án", depth=1, ai_result=result, fields=FIELDS),
        Row(code="1.2", title="Kỹ sư triển khai", depth=1, ai_result=AiResult.DAT),
    )


def _bidder(rows02b: tuple[Row, ...]) -> BidderReport:
    return BidderReport(name="Công ty A", tax_code="0101234567", rows02b=rows02b)


def _pkg(b: BidderReport) -> PackageReport:
    return PackageReport(code="G-01", name="Gói", is_draft=False, generated_at=NOW, bidders=(b,))


def _ws(b: BidderReport):  # type: ignore[no-untyped-def]
    return load_workbook(BytesIO(mau02b.build_mau02b(_pkg(b), b))).active


def _cells(ws) -> dict[str, object]:  # type: ignore[no-untyped-def]
    return {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}


def test_gom_nhan_su_va_qua_trinh_cong_tac_theo_thu_tu() -> None:
    people = mau02b.people_of(_rows()[1])
    assert [p.info.get("ho_ten") for p in people] == ["Nguyễn Văn Thử", "Trần Thị Mẫu"]
    assert people[0].info["cccd"] == CCCD and "khac" not in people[0].info
    assert [h.get("thoi_gian") for h in people[0].history] == ["2015–2020", "2020–nay"]
    assert people[1].history == [{"don_vi": "Công ty C"}]


def test_bo_cuc_sheet_bang_nhan_su_va_cong_tac() -> None:
    ws = _ws(_bidder(_rows()))
    assert ws.title == "Mẫu số 02B" and ws["A1"].value == "BẢNG ĐÁNH GIÁ NHÂN SỰ CHỦ CHỐT — MẪU SỐ 02B"
    cells = _cells(ws)
    values = list(cells.values())
    assert "VỊ TRÍ 1.1: Chủ nhiệm dự án" in values
    assert not any(str(v).startswith("VỊ TRÍ 1.2") for v in values)  # vị trí không có nhân sự → không bảng

    head = next(k for k, v in cells.items() if v == "Số CCCD/CMND")
    r = int(head[1:])
    assert [ws[f"{col}{r}"].value for col in "ABCDEFGH"] == list(mau02b.PERSON_HEADERS)
    first = [ws[f"{col}{r + 1}"].value for col in "ABCDEFGH"]
    assert first == ["1", "Nguyễn Văn Thử", CCCD, "Kỹ sư CNTT", "PMP", "7", "0900000001", "thu@example.test"]
    assert ws[f"C{r + 1}"].data_type == "s"  # CCCD là chuỗi, giữ số 0 đầu
    assert ws[f"B{r + 2}"].value == "Trần Thị Mẫu"

    hist = next(k for k, v in cells.items() if v == "Đơn vị công tác")
    h = int(hist[1:])
    assert [ws[f"{col}{h + 1}"].value for col in "ABCDE"] == [
        "1",
        "Nguyễn Văn Thử",
        "2015–2020",
        "=HYPERLINK(1)",
        None,
    ]
    assert ws[f"D{h + 1}"].data_type == "s"  # chuỗi giống công thức vẫn là chữ
    assert [ws[f"{col}{h + 2}"].value for col in "BCD"] == ["Nguyễn Văn Thử", "2020–nay", "Công ty B"]
    assert [ws[f"{col}{h + 3}"].value for col in "BD"] == ["Trần Thị Mẫu", "Công ty C"]


def test_ket_luan_la_cong_thuc_nhu_mau_01() -> None:
    ws = _ws(_bidder(_rows()))
    formulas = [v for v in _cells(ws).values() if isinstance(v, str) and v.startswith("=IF(COUNTIFS(")]
    assert len(formulas) == 2


def test_zip_chi_co_mau02b_khi_co_tieu_chi_va_lamro_gom_02b() -> None:
    with_02b = _bidder(_rows(AiResult.CAN_LAM_RO))
    names = ZipFile(BytesIO(build_zip(_pkg(with_02b)))).namelist()
    assert names == [
        "TongHop.xlsx",
        "Mau01_Cong_ty_A.xlsx",
        "Mau02B_Cong_ty_A.xlsx",
        "LamRo_Cong_ty_A.xlsx",
    ]
    assert [(f, r.code) for f, r in clarification_rows(with_02b)] == [("Mẫu 02B", "1.1")]
    without = BidderReport(name="Công ty A", tax_code=None)
    assert "Mau02B_Cong_ty_A.xlsx" not in ZipFile(BytesIO(build_zip(_pkg(without)))).namelist()
