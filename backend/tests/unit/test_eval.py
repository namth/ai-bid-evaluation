"""TASK-029: bộ đo TC-35 (`backend/eval`) — chấm điểm, báo cáo không lộ tên, dry-run chạy không cần DB."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from eval.__main__ import main
from eval.model import FieldObs, Item, Label, parse_labels
from eval.report import render
from eval.score import score

AT = datetime(2026, 3, 5, 9, 30)


def _item(code: str, ai: str, form: str = "MAU_01", bidder: str = "Cty X", **kw: object) -> Item:
    return Item(bidder=bidder, form=form, code=code, ai_result=ai, **kw)  # type: ignore[arg-type]


def test_chap_nhan_danh_dau_sai_va_thieu_ket_qua() -> None:
    items = [
        _item("1", "DAT", citations_verified=(True,)),
        _item("2", "CAN_LAM_RO"),
        _item("3", "KHONG_DAT", citations_verified=(True, False)),
        _item("9", "DAT", citations_verified=(True,)),  # không có nhãn → bỏ qua
    ]
    labels = {
        ("Cty X", "MAU_01", "1"): Label("DAT"),
        ("Cty X", "MAU_01", "2"): Label("DAT"),
        ("Cty X", "MAU_01", "3"): Label("DAT"),
        ("Cty X", "MAU_01", "4"): Label("KHONG_DAT"),  # hệ thống không có kết quả
    }
    s = score(items, labels)
    f = s.forms["MAU_01"]
    assert (f.labeled, f.correct, f.accepted, f.flagged, f.wrong) == (4, 1, 1, 1, 1)
    assert f.accuracy == Decimal("0.25") and f.wrong_codes == [("Cty X", "3")]
    assert s.missing_items == [("Cty X", "MAU_01", "4")] and s.unlabeled == 1
    assert (s.decided, s.decided_all_verified) == (3, 2)
    passes = s.passes()
    assert passes == {"MAU_01": False, "CITATION_VERIFIED_100": False}


def test_truong_trich_so_khop_theo_gia_tri_va_bat_gia_tri_bia() -> None:
    it = _item(
        "1",
        "DAT",
        citations_verified=(True,),
        fields={
            "gia": FieldObs("1 tỷ 200 triệu", True),
            "ten": FieldObs("  Gói   ABC ", True),
            "bao_lanh": FieldObs("BL-1", False),
            "sai": FieldObs("5", True),
        },
    )
    lab = Label("DAT", {"gia": "1.200.000.000", "ten": "gói abc", "bao_lanh": None, "sai": "6", "thieu": "x"})
    fs = score([it], {("Cty X", "MAU_01", "1"): lab}).fields
    assert (fs.correct, fs.wrong, fs.missing, fs.fabricated, fs.unverified) == (2, 1, 1, 1, 1)
    assert fs.fabricated_keys == [("Cty X", "1", "bao_lanh")]


def test_nguong_theo_mau() -> None:
    items = [_item(str(i), "DAT", form="MAU_02", citations_verified=(True,)) for i in range(4)]
    labels = {("Cty X", "MAU_02", str(i)): Label("DAT" if i else "KHONG_DAT") for i in range(4)}
    assert score(items, labels).passes()["MAU_02"] is True  # 3/4 = 75% đúng ngưỡng


def test_bao_cao_an_ten_nha_thau() -> None:
    items = [_item("1", "KHONG_DAT", bidder="Công ty Thật Sự", citations_verified=(True,))]
    labels = {("Công ty Thật Sự", "MAU_01", "1"): Label("DAT")}
    text = render(score(items, labels), bidders=["Công ty Thật Sự"], at=AT, source="t", model="m")
    assert "Công ty Thật Sự" not in text
    assert "NT1 / 1" in text and "KHÔNG ĐẠT" in text and "QA-REPORT 2026-03-05 09:30" in text


@pytest.mark.parametrize(
    "raw",
    [{}, {"bidders": {"A": {"MAU_01": {"1": {"result": "CAN_LAM_RO"}}}}}, {"bidders": {"A": []}}],
)
def test_nhan_sai_dinh_dang_bao_loi(raw: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        parse_labels(raw)


def test_dry_run_in_bao_cao(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "## Độ chính xác theo mẫu (TC-35)" in out and "Giá trị bịa ra" in out
    assert "Công ty Giả" not in out
    target = tmp_path / "r.md"
    assert main(["--dry-run", "--out", str(target)]) == 0
    assert target.read_text(encoding="utf-8").startswith("# QA-REPORT")


def test_che_do_that_thieu_tham_so() -> None:
    with pytest.raises(SystemExit):
        main([])
