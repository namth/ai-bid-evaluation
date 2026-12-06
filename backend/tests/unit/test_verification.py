"""TASK-013: hậu kiểm bằng code (BR-03/04/05/06/22) — bất biến INV-1, INV-2."""

from __future__ import annotations

from app.models.enums import AiResult, CriterionKind
from app.schemas.assessment import CalcStepOut, CitationIn, CriterionAssessment, FieldOut
from app.services import verification as v

F = "file-1"
PAGES = {
    (F, 1): "Doanh thu bình quân 3 năm: 12.500.000.000 đồng.\nNăm 2023 hoàn thành ngày 15/03/2024.",
    (F, 2): "Trang hai nói về hợp đồng tương tự.",
}
REQ = "Doanh thu bình quân tối thiểu 10.000.000.000 đồng"


def cite(quote: str, page: int = 1, file_id: str = F) -> CitationIn:
    return CitationIn(file_id=file_id, page_number=page, exact_quote=quote)


def test_normalize_unicode_dash_quote_whitespace() -> None:
    assert v.normalize("A–B  “x”\n y") == 'a-b "x" y'
    assert v.normalize("thanh-\ntoán") == "thanhtoán"
    assert v.normalize("a | b") == "a b"


def test_quote_matches_va_vat_trang() -> None:
    assert v.quote_matches("12.500.000.000 đồng", PAGES[(F, 1)])
    assert not v.quote_matches("13.500.000.000 đồng", PAGES[(F, 1)])
    assert not v.quote_matches("ab", PAGES[(F, 1)])  # quá ngắn
    assert v.quote_matches("15/03/2024. Trang hai", PAGES[(F, 1)], PAGES[(F, 2)])


def _qual(result: str = "DAT", quote: str = "12.500.000.000 đồng", value: str = "12.500.000.000"):
    return CriterionAssessment(
        result=result,  # type: ignore[arg-type]
        reason="ok",
        extracted_fields=[FieldOut(key="dt", value=value, type="money", citations=[cite(quote)])],
        citations=[cite(quote)],
    )


def _decide(a: CriterionAssessment | None, **kw):  # type: ignore[no-untyped-def]
    base = dict(
        kind=CriterionKind.QUALITATIVE,
        requirement=REQ,
        formula=None,
        field_specs=[v.FieldSpec("dt", "money")],
        assessment=a,
        pages=PAGES,
        calls=[],
    )
    base.update(kw)
    return v.decide(**base)  # type: ignore[arg-type]


def test_dat_khi_citation_va_gia_tri_khop() -> None:
    r = _decide(_qual())
    assert r.ai_result is AiResult.DAT and r.reasons == []


def test_quote_bia_dat_thanh_can_lam_ro() -> None:  # TC-10
    r = _decide(_qual(quote="Doanh thu bình quân 99.000.000.000 đồng"))
    assert r.ai_result is AiResult.CAN_LAM_RO and "QUOTE_NOT_FOUND" in r.reasons


def test_gia_tri_khong_nam_trong_quote() -> None:  # TC-13
    r = _decide(_qual(value="20.000.000.000"))
    assert r.ai_result is AiResult.CAN_LAM_RO and "VALUE_NOT_IN_QUOTE" in r.reasons


def test_thieu_citation_file_ngoai_pham_vi() -> None:
    a = _qual()
    a.citations = [cite("12.500.000.000 đồng", file_id="khac")]
    a.extracted_fields[0].citations = [cite("12.500.000.000 đồng", file_id="khac")]
    r = _decide(a)
    assert r.ai_result is AiResult.CAN_LAM_RO and "QUOTE_NOT_FOUND" in r.reasons


def test_dat_khong_co_citation_nao() -> None:
    a = CriterionAssessment(result="DAT", reason="x")
    r = _decide(a, field_specs=[])
    assert r.ai_result is AiResult.CAN_LAM_RO and "MISSING_CITATION" in r.reasons


def test_thieu_truong_bat_buoc_va_unparseable() -> None:
    assert "MISSING_DATA" in _decide(CriterionAssessment(result="KHONG_DAT")).reasons
    r = _decide(_qual(value="abc"))
    assert "NUMBER_UNPARSEABLE" in r.reasons


def test_schema_invalid_va_llm_uncertain() -> None:
    assert _decide(None).reasons == ["SCHEMA_INVALID"]
    r = _decide(_qual("UNCERTAIN"))
    assert r.ai_result is AiResult.CAN_LAM_RO and "LLM_UNCERTAIN" in r.reasons


def test_input_mismatch_br22() -> None:
    r = _decide(_qual(), reference={"dt": "9999"})
    assert "INPUT_MISMATCH" in r.reasons


# ---- BR-06 ----


def _quant(result: str, call_result: str, expr: str = "dt >= 10000000000", val: str = "12500000000"):
    call = v.ToolCallRecord(
        "AGENT", expr, {"dt": {"type": "money", "value": val, "field_path": "dt"}}, call_result
    )
    a = _qual(result)
    a.calculation_steps = [CalcStepOut(description="so sánh", result=call_result)]
    return a, call


def test_dinh_luong_khop_replay_dat() -> None:
    a, call = _quant("DAT", "True")
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call])
    assert r.ai_result is AiResult.DAT and r.replay_ok is True


def test_dinh_luong_khong_tool_call() -> None:  # TC-01
    r = _decide(_qual(), kind=CriterionKind.QUANTITATIVE)
    assert "REPLAY_MISMATCH" in r.reasons


def test_replay_ket_qua_lech() -> None:
    a, call = _quant("DAT", "False")
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call])
    assert "REPLAY_MISMATCH" in r.reasons


def test_ket_luan_nguoc_voi_boolean() -> None:
    a, call = _quant("KHONG_DAT", "True")
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call])
    assert "REPLAY_MISMATCH" in r.reasons


def test_hang_so_bia_khong_co_trong_yeu_cau() -> None:
    a, call = _quant("DAT", "True", expr="dt >= 5000000000")
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call])
    assert "REPLAY_MISMATCH" in r.reasons


def test_input_tool_khac_gia_tri_truong() -> None:
    a, call = _quant("DAT", "True", val="30000000000")
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call])
    assert r.ai_result is AiResult.CAN_LAM_RO


def test_so_trong_buoc_khong_tu_tool() -> None:
    a, call = _quant("DAT", "True")
    a.calculation_steps = [CalcStepOut(description="x", result="777")]
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call])
    assert "REPLAY_MISMATCH" in r.reasons


def test_formula_origin_do_code_quyet() -> None:
    a, _ = _quant("KHONG_DAT", "True")
    call = v.ToolCallRecord(
        "FORMULA",
        "dt >= 10000000000",
        {"dt": {"type": "money", "value": "12500000000", "field_path": "dt"}},
        "True",
    )
    a.result = "DAT"
    a.calculation_steps = [CalcStepOut(description="f", result="True")]
    r = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call], formula="dt >= 10000000000")
    assert r.ai_result is AiResult.DAT
    r2 = _decide(a, kind=CriterionKind.QUANTITATIVE, calls=[call], formula="dt >= 1")
    assert "REPLAY_MISMATCH" in r2.reasons
