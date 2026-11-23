"""TASK-019: tool tính an toàn (BR-07, DEC-037, DEC-048) — TC-01, TC-02, TC-36."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.services.calc_tool import (
    MAX_EXPRESSION_LEN,
    CalcError,
    coerce_inputs,
    evaluate,
    extract_constants,
    format_result,
    round_vnd,
)

D = Decimal

# ---------- TC-01: chặn biểu thức nguy hiểm ----------


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os')",
        "x.__class__",
        "open('/etc/passwd')",
        "(lambda: 1)()",
        "[a for a in [1]]",
        "a[0]",
        "a ** 2",
        "eval('1')",
        "'chuoi'",
        "1 if a else 2",
        "sum(start=1)",
        "f'{a}'",
        "a := 1",
        "x",  # biến không có trong inputs
        "1 +",  # cú pháp sai
    ],
)
def test_chan_bieu_thuc(expr: str) -> None:
    with pytest.raises(CalcError) as exc:
        evaluate(expr, {"a": D(1)})
    assert exc.value.code == "CALC_REJECTED"


def test_chan_bieu_thuc_qua_dai() -> None:
    expr = " + ".join(["1"] * (MAX_EXPRESSION_LEN // 4 + 10))
    assert len(expr) > MAX_EXPRESSION_LEN
    with pytest.raises(CalcError, match="500"):
        evaluate(expr, {})


@pytest.mark.parametrize("expr", ["-" * 499 + "1", "abs(" * 99 + "1" + ")" * 99, "not " * 124 + "True"])
def test_chan_bieu_thuc_long_sau(expr: str) -> None:
    assert len(expr) <= MAX_EXPRESSION_LEN
    with pytest.raises(CalcError) as exc:
        evaluate(expr, {})
    assert exc.value.code == "CALC_REJECTED"


def test_long_vua_phai_van_chay() -> None:
    assert evaluate("-" * 20 + "1", {}) == D(1)


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("avg([1, 2])", D("1.5")),
        ("a >= b", True),
        ("a < b", False),
        ("sum([a, b, 3])", D(10)),
        ("sum(a, b)", D(7)),
        ("min(a, b)", D(3)),
        ("max([a, b])", D(4)),
        ("abs(b - a - 10)", D(11)),
        ("(a + b) * 2 / 7", D(2)),
        ("not (a < b) and b != 0", True),
        ("not (a > b) and b != 0", False),
        ("1 <= a <= 5", True),
        ("a == 4 or b == 0", True),
        ("-a + 0.5", D("-3.5")),
    ],
)
def test_bieu_thuc_hop_le(expr: str, expected: object) -> None:
    assert evaluate(expr, {"a": D(4), "b": D(3)}) == expected


def test_khong_tra_float_va_so_thap_phan_chinh_xac() -> None:
    result = evaluate("0.1 + 0.2", {})
    assert isinstance(result, Decimal)
    assert result == D("0.3")


def test_chia_cho_khong() -> None:
    with pytest.raises(CalcError) as exc:
        evaluate("a / 0", {"a": D(1)})
    assert exc.value.code == "CALC_ERROR"


def test_avg_rong() -> None:
    with pytest.raises(CalcError) as exc:
        evaluate("avg([])", {})
    assert exc.value.code == "CALC_ERROR"


# ---------- TC-02: tiền Decimal + ROUND_HALF_UP ----------


def test_round_vnd_doanh_thu_binh_quan() -> None:
    inputs = {"d23": D(700000000000), "d24": D(735000000000), "d25": D(736902978277)}
    result = evaluate("round_vnd(avg([d23, d24, d25]))", inputs)
    assert result == D(723967659426)
    assert format_result(result) == "723967659426"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0.5", 1), ("2.5", 3), ("1.4999", 1), ("-0.5", -1), ("723967659425.6666", 723967659426)],
)
def test_round_half_up(value: str, expected: int) -> None:
    assert round_vnd(D(value)) == D(expected)


def test_round_vnd_tu_choi_float() -> None:
    with pytest.raises(CalcError):
        round_vnd(0.5)  # type: ignore[arg-type]


# ---------- TC-36: hàm ngày ----------

DATES = {"dong_thau": date(2025, 3, 12), "het_han": date(2025, 6, 10), "tot_nghiep": date(2020, 3, 15)}


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("days_between(dong_thau, het_han)", D(90)),
        ("days_between(het_han, dong_thau)", D(-90)),
        ("days_between(dong_thau, het_han) >= 90", True),
        ("add_days(dong_thau, 90) == het_han", True),
        ("add_days(dong_thau, -12)", date(2025, 2, 28)),
        ("add_months(date(2025, 1, 31), 1)", date(2025, 2, 28)),
        ("add_months(date(2024, 1, 31), 1)", date(2024, 2, 29)),
        ("add_months(date(2025, 3, 31), -1)", date(2025, 2, 28)),
        ("add_years(date(2024, 2, 29), 1)", date(2025, 2, 28)),
        ("add_years(dong_thau, -3) <= date(2023, 1, 1)", True),
        ("add_years(dong_thau, -3) <= date(2022, 3, 11)", False),
        ("years_between(tot_nghiep, date(2025, 3, 14))", D(4)),
        ("years_between(tot_nghiep, date(2025, 3, 15))", D(5)),
        ("years_between(date(2025, 3, 15), tot_nghiep)", D(-5)),
        ("min(dong_thau, het_han)", date(2025, 3, 12)),
        ("het_han > dong_thau", True),
    ],
)
def test_ham_ngay(expr: str, expected: object) -> None:
    assert evaluate(expr, DATES) == expected


@pytest.mark.parametrize(
    "expr",
    [
        "dong_thau + 1",
        "het_han - dong_thau",
        "dong_thau > 5",
        "add_days(dong_thau, 1.5)",
        "days_between(dong_thau, 5)",
        "round_vnd(dong_thau)",
        "sum([dong_thau, 1])",
        "dong_thau and True",
        "True + 1",
    ],
)
def test_sai_kieu(expr: str) -> None:
    with pytest.raises(CalcError) as exc:
        evaluate(expr, DATES)
    assert exc.value.code == "CALC_TYPE_ERROR"


def test_ngay_khong_ton_tai() -> None:
    with pytest.raises(CalcError) as exc:
        evaluate("date(2025, 2, 30)", {})
    assert exc.value.code == "CALC_ERROR"


def test_format_result() -> None:
    assert format_result(D("1.50")) == "1.5"
    assert format_result(D("100")) == "100"
    assert format_result(D("-0")) == "0"
    assert format_result(True) == "True"
    assert format_result(date(2025, 3, 12)) == "2025-03-12"


# ---------- inputs từ tool_calls.inputs (docs/06) ----------


def test_coerce_inputs() -> None:
    inputs = coerce_inputs(
        {
            "dt": {"type": "money", "value": "723967659425.6666"},
            "tl": {"type": "percent", "value": "1.5"},
            "ngay": {"type": "date", "value": "2025-03-12"},
            "co": {"type": "bool", "value": "true"},
        }
    )
    assert inputs == {"dt": D("723967659425.6666"), "tl": D("1.5"), "ngay": date(2025, 3, 12), "co": True}


@pytest.mark.parametrize(
    "spec",
    [
        {"x": {"type": "money", "value": 1.5}},  # float bị cấm (INV-3)
        {"x": {"type": "money", "value": "NaN"}},
        {"x": {"type": "money", "value": "Infinity"}},
        {"x": {"type": "date", "value": "12/03/2025"}},  # input tool phải ISO
        {"x": {"type": "text", "value": "abc"}},
        {"Sum": {"type": "number", "value": "1"}},  # tên biến sai quy ước
        {"avg": {"type": "number", "value": "1"}},  # trùng tên hàm
    ],
)
def test_coerce_inputs_tu_choi(spec: dict[str, dict[str, object]]) -> None:
    with pytest.raises(CalcError):
        coerce_inputs(spec)


def test_extract_constants() -> None:
    consts = extract_constants("round_vnd(avg([d1, d2, d3])) >= 8000000000 and x * 0.5 > 1")
    assert consts == [D(8000000000), D("0.5"), D(1)]
