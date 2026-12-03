"""TASK-020: phát lại tool tính (BR-06, BR-21) — TC-11, TC-39, TC-40, INV-1."""

from __future__ import annotations

from app.models.enums import AiResult, CriterionKind
from app.schemas.assessment import CalcStepOut, CitationIn, CriterionAssessment, FieldOut
from app.services import verification as v

F = "file-1"
PAGES = {(F, 1): "Doanh thu bình quân 12.500.000.000 đồng. Hiệu lực hợp đồng 365 ngày."}


def _assess(result: str, call_result: str) -> CriterionAssessment:
    cite = CitationIn(file_id=F, page_number=1, exact_quote="12.500.000.000 đồng")
    return CriterionAssessment(
        result=result,
        reason="ok",
        extracted_fields=[FieldOut(key="dt", value="12.500.000.000", type="money", citations=[cite])],
        citations=[cite],
        calculation_steps=[CalcStepOut(description="so sánh", result=call_result)],
    )


def _call(expr: str, origin: str = "AGENT", result: str = "True") -> v.ToolCallRecord:
    inputs = {"dt": {"type": "money", "value": "12500000000", "field_path": "dt"}}
    return v.ToolCallRecord(origin, expr, inputs, result)


def _decide(requirement: str, call: v.ToolCallRecord, result: str = "DAT", formula: str | None = None):  # type: ignore[no-untyped-def]
    return v.decide(
        kind=CriterionKind.QUANTITATIVE,
        requirement=requirement,
        formula=formula,
        field_specs=[v.FieldSpec("dt", "money")],
        assessment=_assess(result, call.result),
        pages=PAGES,
        calls=[call],
    )


def test_hang_so_sai_so_voi_yeu_cau_la_replay_mismatch_tc39() -> None:
    r = _decide("Doanh thu tối thiểu 8.000.000.000 đồng", _call("dt >= 9000000000"))
    assert "REPLAY_MISMATCH" in r.reasons and r.ai_result is AiResult.CAN_LAM_RO


def test_hang_so_dung_voi_yeu_cau_ok_tc39() -> None:
    r = _decide("Doanh thu tối thiểu 8.000.000.000 đồng", _call("dt >= 8000000000"))
    assert r.ai_result is AiResult.DAT and r.replay_ok is True


def test_hang_so_365_co_trong_yeu_cau_ok_tc39() -> None:
    r = _decide("Thời gian hiệu lực tối thiểu 365 ngày", _call("dt >= 365"))
    assert "REPLAY_MISMATCH" not in r.reasons


def test_cong_thuc_do_code_quyet_ket_qua_tc40() -> None:
    # LLM nói DAT nhưng công thức BR-21 cho False → KHONG_DAT
    r = _decide(
        "Doanh thu tối thiểu 20.000.000.000 đồng",
        _call("dt >= 20000000000", origin="FORMULA", result="False"),
        result="DAT",
        formula="dt >= 20000000000",
    )
    assert r.ai_result is AiResult.KHONG_DAT


def test_hai_nha_thau_cung_cong_thuc_cung_bieu_thuc_tc40() -> None:
    expr = "dt >= 10000000000"
    a = _decide("Doanh thu tối thiểu 10.000.000.000 đồng", _call(expr, "FORMULA"), formula=expr)
    b = _decide("Doanh thu tối thiểu 10.000.000.000 đồng", _call(expr, "FORMULA"), formula=expr)
    assert a.ai_result is b.ai_result is AiResult.DAT
