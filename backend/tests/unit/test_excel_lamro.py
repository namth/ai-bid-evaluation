"""TASK-017: LamRo_<NT>.xlsx và gói zip (BR-13)."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook

from app.models.enums import AiResult
from app.services.excel import lamro
from app.services.excel.bundle import build_zip, zip_name
from app.services.excel.common import slug, unique_slugs
from app.services.excel.model import BidderReport, PackageReport, Row

NOW = datetime(2026, 3, 5, 9, 30)


def _clr(code: str, **kw: object) -> Row:
    return Row(code=code, title=f"TC {code}", requirement="yc", ai_result=AiResult.CAN_LAM_RO, **kw)  # type: ignore[arg-type]


def _pkg(*bidders: BidderReport, draft: bool = True) -> PackageReport:
    return PackageReport(code="G/01", name="Gói", is_draft=draft, generated_at=NOW, bidders=bidders)


def test_chi_liet_ke_tieu_chi_can_lam_ro_voi_cot_trong_cho_chuyen_vien() -> None:
    b = BidderReport(
        name="NT A",
        tax_code=None,
        rows=(
            Row(code="1", title="ok", ai_result=AiResult.DAT),
            _clr(
                "2",
                reason_codes=("MISSING_DATA", "REPLAY_MISMATCH"),
                citations=("a.pdf — tr. 3", "a.pdf — tr. 4"),
            ),
            Row(code="G", title="nhóm", is_group=True),
            Row(code="3", title="chưa", ai_result=AiResult.PENDING),
        ),
    )
    ws = load_workbook(BytesIO(lamro.build_lamro(_pkg(b), b))).active
    assert ws.title == "Cần làm rõ"
    assert ws.cell(4, 1).value == "STT"
    assert ws["A5"].value == 1 and ws["B5"].value == "Mẫu 01" and ws["C5"].value == "2. TC 2"
    assert "MISSING_DATA — Không tìm thấy dữ liệu" in ws["E5"].value
    assert "REPLAY_MISMATCH" in ws["E5"].value
    assert ws["F5"].value == "a.pdf — tr. 3\na.pdf — tr. 4"
    assert ws["G5"].value in (None, "")
    assert ws["A6"].value is None  # PENDING và nhóm không vào danh sách


def test_chong_cong_thuc_trong_lamro() -> None:
    b = BidderReport(name="=1+1", tax_code=None, rows=(_clr("1", ai_reason="=SUM(1)"),))
    ws = load_workbook(BytesIO(lamro.build_lamro(_pkg(b), b))).active
    assert all(c.data_type != "f" for r in ws.iter_rows() for c in r)


def test_zip_chi_co_lamro_cho_nha_thau_can_lam_ro() -> None:
    a = BidderReport(name="Công ty Đại Phát", tax_code=None, rows=(_clr("1"),))
    b = BidderReport(
        name="Công ty Bình An", tax_code=None, rows=(Row(code="1", title="x", ai_result=AiResult.DAT),)
    )
    with ZipFile(BytesIO(build_zip(_pkg(a, b)))) as zf:
        assert sorted(zf.namelist()) == [
            "LamRo_Cong_ty_Dai_Phat.xlsx",
            "Mau01_Cong_ty_Binh_An.xlsx",
            "Mau01_Cong_ty_Dai_Phat.xlsx",
            "TongHop.xlsx",
        ]
        for n in zf.namelist():
            load_workbook(BytesIO(zf.read(n)))


def test_ten_trung_va_ky_tu_duong_dan_khong_thoat_zip() -> None:
    assert slug("../../etc/passwd") == "etc_passwd"
    assert slug("   ") == "NT"
    assert unique_slugs(["A", "A", "a"]) == ["A", "A_2", "a"]
    a = BidderReport(name="../x", tax_code=None, rows=())
    with ZipFile(BytesIO(build_zip(_pkg(a, a)))) as zf:
        assert all("/" not in n and ".." not in n for n in zf.namelist())
        assert len(set(zf.namelist())) == len(zf.namelist()) == 3  # 2 Mau01 + TongHop


def test_ten_zip_theo_br13() -> None:
    assert zip_name("HH-2026/01", NOW, is_draft=True) == "HH_2026_01_20260305-0930_NHAP.zip"
    assert zip_name("HH-2026/01", NOW, is_draft=False) == "HH_2026_01_20260305-0930.zip"
