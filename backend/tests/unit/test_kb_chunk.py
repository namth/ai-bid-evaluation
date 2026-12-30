"""BR-12: cắt văn bản pháp lý theo Điều/Khoản, giữ ngữ cảnh qua trang, chồng khi khoản dài."""

from __future__ import annotations

from app.services.ingest import CHUNK_MAX_CHARS, chunk_kb

PAGE = """LUẬT ĐẤU THẦU
Điều 5. Tư cách hợp lệ của nhà thầu
1. Nhà thầu là tổ chức có tư cách hợp lệ khi đáp ứng:
a) Có đăng ký thành lập;
b) Hạch toán tài chính độc lập;
2. Nhà thầu là cá nhân có năng lực hành vi dân sự.
Điều 6. Bảo đảm cạnh tranh"""


def test_cat_theo_dieu_khoan_kem_meta() -> None:
    chunks, article, heading = chunk_kb(PAGE)
    assert [m for _, m in chunks] == [
        {"article": "", "clause": ""},
        {"article": "5", "clause": ""},
        {"article": "5", "clause": "1"},
        {"article": "5", "clause": "2"},
        {"article": "6", "clause": ""},
    ]
    assert (article, heading) == ("6", "Điều 6. Bảo đảm cạnh tranh")


def test_khoan_mang_tieu_de_dieu_va_giu_diem_con() -> None:
    chunks, _, _ = chunk_kb(PAGE)
    clause1 = chunks[2][0]
    assert clause1.startswith("Điều 5. Tư cách hợp lệ của nhà thầu\n1. Nhà thầu là tổ chức")
    assert "a) Có đăng ký thành lập;" in clause1 and "b) Hạch toán" in clause1


def test_dieu_vat_trang_noi_tiep_sang_trang_sau() -> None:
    _, article, heading = chunk_kb(PAGE)
    chunks, _, _ = chunk_kb("3. Khoản nằm ở trang sau", article, heading)
    text = "Điều 6. Bảo đảm cạnh tranh\n3. Khoản nằm ở trang sau"
    assert chunks == [(text, {"article": "6", "clause": "3"})]


def test_khoan_dai_cat_theo_cau_cung_meta() -> None:
    long = "Điều 7. Quy định dài\n1. " + " ".join(f"Câu số {i} mô tả yêu cầu chi tiết." for i in range(120))
    chunks, _, _ = chunk_kb(long)
    pieces = [c for c, m in chunks if m == {"article": "7", "clause": "1"}]
    assert len(pieces) > 1 and all(len(c) <= CHUNK_MAX_CHARS for c in pieces)


def test_dieu_co_hau_to_chu_va_khoan_viet_day_du() -> None:
    chunks, _, _ = chunk_kb("Điều 12a. Bổ sung\nKhoản 3 Nội dung bổ sung")
    assert chunks[-1][1] == {"article": "12a", "clause": "3"}


def test_trang_rong_khong_sinh_chunk() -> None:
    assert chunk_kb("  \n ")[0] == []
