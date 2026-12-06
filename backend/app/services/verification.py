"""Hậu kiểm bằng code kết quả Agent (BR-03, BR-04, BR-05, BR-06, BR-22) — hàm thuần, không I/O.

LLM chỉ đề xuất; kết luận cuối do code quyết (INV-1, INV-2). Mọi lý do Cần làm rõ là mã BR-04.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.models.enums import AiResult, CriterionKind
from app.schemas.assessment import CitationIn, CriterionAssessment, FieldOut
from app.services import calc_tool, numbers

MIN_QUOTE_CHARS = 5
STANDARD_CONSTANTS = frozenset({Decimal(0), Decimal(1), Decimal(12), Decimal(100), Decimal(365)})

# ---------------- BR-05: chuẩn hoá & khớp chuỗi con ----------------

_DASHES = "–—−‐‑‒―"
_DQUOTES = "“”„‟«»″"
_SQUOTES = "‘’‚‛′`´"
_INVISIBLE = "­​‌‍⁠﻿"
_TRANS = str.maketrans(
    {**{c: "-" for c in _DASHES}, **{c: '"' for c in _DQUOTES}, **{c: "'" for c in _SQUOTES}}
    | {ord(c): None for c in _INVISIBLE}
    | {ord("|"): " "}
)
_HYPHEN_BREAK = re.compile(r"-\s*\n\s*")
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    s = unicodedata.normalize("NFC", text)
    s = s.translate(_TRANS)
    s = _HYPHEN_BREAK.sub("", s)  # sau khi gạch ngang đã thống nhất thành '-'
    return _SPACES.sub(" ", s).strip().lower()


def quote_matches(quote: str, page_text: str, next_page_text: str | None = None) -> bool:
    """Quote chuẩn hoá phải là chuỗi con chính xác của trang (hoặc trang nối trang kế khi vắt trang)."""
    q = normalize(quote)
    if len(q) < MIN_QUOTE_CHARS:
        return False
    if q in normalize(page_text):
        return True
    return next_page_text is not None and q in normalize(page_text + "\n" + next_page_text)


# ---------------- BR-03/BR-10: giá trị trong quote ----------------

NUMERIC_TYPES = ("money", "number", "percent")


@dataclass(frozen=True)
class ParsedValue:
    kind: str  # money | number | percent | date
    number: Decimal | None = None
    day: date | None = None

    def canonical(self) -> str:
        if self.day is not None:
            return self.day.isoformat()
        return calc_tool.format_result(self.number if self.number is not None else Decimal(0))


def parse_value(kind: str, text: str) -> ParsedValue:
    """Chuẩn hoá chuỗi giá trị theo BR-10. Ném `numbers.NumberUnparseable` / `DateUnparseable`."""
    s = text.strip()
    if kind == "date":
        return ParsedValue(kind, day=numbers.parse_vn_date(s))
    if kind == "percent":
        s = s if s.endswith("%") else s + "%"
        return ParsedValue(kind, number=numbers.parse_vn_percent(s))
    if kind in ("money", "number"):
        return ParsedValue(kind, number=numbers.parse_vn_number(s))
    raise ValueError(f"kiểu không hỗ trợ: {kind}")


def value_in_quote(pv: ParsedValue, quote: str) -> bool:
    """Giá trị nhập có bằng một giá trị parse được từ quote (sau đổi đơn vị) không."""
    if pv.day is not None:
        return pv.day in numbers.find_dates(quote)
    return pv.number is not None and pv.number in numbers.find_numbers(quote)


# ---------------- Dữ liệu vào/ra ----------------


@dataclass(frozen=True)
class ToolCallRecord:
    origin: str  # AGENT | FORMULA
    expression: str
    inputs: Mapping[str, Mapping[str, object]]  # {biến: {type, value, field_path}}
    result: str


@dataclass(frozen=True)
class FieldSpec:
    key: str
    type: str
    required: bool = True


@dataclass(frozen=True)
class VerifiedCitation:
    file_id: str
    page_number: int
    exact_quote: str
    verified: bool
    field_path: str | None


@dataclass(frozen=True)
class ReplayedCall:
    record: ToolCallRecord
    replay_result: str | None
    match: bool


@dataclass
class Verdict:
    ai_result: AiResult
    reasons: list[str]
    citations: list[VerifiedCitation] = field(default_factory=list)
    replay: list[ReplayedCall] = field(default_factory=list)
    replay_ok: bool | None = None


def _add(reasons: list[str], code: str) -> None:
    if code not in reasons:
        reasons.append(code)


# ---------------- BR-05: kiểm citation ----------------


def verify_citation(
    c: CitationIn, pages: Mapping[tuple[str, int], str], field_path: str | None
) -> VerifiedCitation:
    """`pages` = {(file_id, số trang): văn bản đối chiếu}; file/trang ngoài phạm vi → không xác minh."""
    text = pages.get((c.file_id, c.page_number))
    ok = text is not None and quote_matches(c.exact_quote, text, pages.get((c.file_id, c.page_number + 1)))
    return VerifiedCitation(c.file_id, c.page_number, c.exact_quote, ok, field_path)


# ---------------- BR-06: phát lại ----------------


def replay_calls(calls: Sequence[ToolCallRecord]) -> list[ReplayedCall]:
    out: list[ReplayedCall] = []
    for c in calls:
        try:
            value = calc_tool.evaluate(c.expression, calc_tool.coerce_inputs(c.inputs))
            replay: str | None = calc_tool.format_result(value)
        except calc_tool.CalcError:
            replay = None
        out.append(ReplayedCall(c, replay, replay is not None and replay == c.result))
    return out


def _allowed_constants(requirement: str) -> set[Decimal]:
    allowed: set[Decimal] = set()
    for n in numbers.find_numbers(requirement):
        allowed.update({n, n / 100})
    for d in numbers.find_dates(requirement):
        allowed.update({Decimal(d.year), Decimal(d.month), Decimal(d.day)})
    return allowed


def constants_ok(expression: str, requirement: str) -> bool:
    try:
        consts = calc_tool.extract_constants(expression)
    except calc_tool.CalcError:
        return False
    allowed = _allowed_constants(requirement)
    return all(c in STANDARD_CONSTANTS or c in allowed or c.normalize() in allowed for c in consts)


def _step_numbers_match(steps_results: Sequence[str], tool_results: Sequence[str]) -> bool:
    """Mọi số/ngày xuất hiện trong calculation_steps[].result phải bằng một kết quả tool (BR-06 bước 2)."""
    tool_nums: set[Decimal] = set()
    tool_dates: set[date] = set()
    for r in tool_results:
        tool_nums.update(numbers.find_numbers(r))
        tool_dates.update(numbers.find_dates(r))
    for text in steps_results:
        for d in numbers.find_dates(text):
            if d not in tool_dates:
                return False
        for n in numbers.find_numbers(re.sub(r"\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4}", " ", text)):
            if n not in tool_nums and n not in tool_dates_as_numbers(tool_dates):
                return False
    return True


def tool_dates_as_numbers(dates: set[date]) -> set[Decimal]:
    out: set[Decimal] = set()
    for d in dates:
        out.update({Decimal(d.year), Decimal(d.month), Decimal(d.day)})
    return out


def _is_bool(s: str) -> bool:
    return s in ("True", "False")


# ---------------- Quyết định cuối ----------------


def decide(
    *,
    kind: CriterionKind,
    requirement: str,
    formula: str | None,
    field_specs: Sequence[FieldSpec],
    assessment: CriterionAssessment | None,
    pages: Mapping[tuple[str, int], str],
    calls: Sequence[ToolCallRecord],
    reference: Mapping[str, str] | None = None,
    llm_uncertain: Sequence[str] = (),
    schema_invalid: bool = False,
) -> Verdict:
    """Áp BR-03/04/05/06/22. `reference` = {khoá field: giá trị chuẩn nhập tay} (vd gia_du_thau).

    `calls` đã gồm cả tool call `origin=FORMULA` do code chạy (nếu có `formula`).
    """
    reasons: list[str] = []
    if schema_invalid or assessment is None:
        return Verdict(AiResult.CAN_LAM_RO, ["SCHEMA_INVALID"])
    for code in llm_uncertain:
        _add(reasons, code)
    if assessment.result == "UNCERTAIN":
        _add(reasons, "LLM_UNCERTAIN")

    fields = {f.key: f for f in assessment.extracted_fields}
    specs = {s.key: s for s in field_specs}

    # BR-05 + BR-03 (citation)
    cites: list[VerifiedCitation] = []
    for c in assessment.citations:
        cites.append(verify_citation(c, pages, None))
    for f in assessment.extracted_fields:
        for c in f.citations:
            cites.append(verify_citation(c, pages, f.key))
    for vc in cites:
        if len(vc.exact_quote.strip()) < MIN_QUOTE_CHARS:
            _add(reasons, "MISSING_CITATION")
        elif not vc.verified:
            _add(reasons, "QUOTE_NOT_FOUND")

    # MISSING_DATA (BR-21)
    for s in field_specs:
        got = fields.get(s.key)
        if s.required and (got is None or not (got.value or "").strip()):
            _add(reasons, "MISSING_DATA")

    # Field có giá trị phải có citation; số/ngày phải parse được (BR-10) và khớp quote (BR-03)
    parsed: dict[str, ParsedValue] = {}
    for f in assessment.extracted_fields:
        if not (f.value or "").strip():
            continue
        good = [c for c in f.citations if len(c.exact_quote.strip()) >= MIN_QUOTE_CHARS]
        if not good:
            _add(reasons, "MISSING_CITATION")
        kind_f = specs[f.key].type if f.key in specs else f.type
        if kind_f in (*NUMERIC_TYPES, "date"):
            try:
                pv = parse_value(kind_f, f.value or "")
            except numbers.NumberUnparseable:
                _add(reasons, "NUMBER_UNPARSEABLE")
                continue
            except numbers.DateUnparseable:
                _add(reasons, "DATE_UNPARSEABLE")
                continue
            parsed[f.key] = pv
            if good and not any(value_in_quote(pv, c.exact_quote) for c in good):
                _add(reasons, "VALUE_NOT_IN_QUOTE")

    # BR-22
    for key, expected in (reference or {}).items():
        pv2 = parsed.get(key)
        if pv2 is not None and pv2.canonical() != expected:
            _add(reasons, "INPUT_MISMATCH")

    # BR-06
    replayed = replay_calls(calls)
    replay_ok: bool | None = None
    needs_replay = kind is CriterionKind.QUANTITATIVE or bool(calls)
    if needs_replay:
        ok = True
        if not calls:
            ok = False  # bước 5
        for rc in replayed:
            if not rc.match:
                ok = False
            if rc.record.origin == "FORMULA":
                if formula is None or rc.record.expression.strip() != formula.strip():
                    ok = False  # bước 7
            elif not constants_ok(rc.record.expression, requirement):
                ok = False  # bước 6
            for var, spec in rc.record.inputs.items():  # bước 4
                fp = str(spec.get("field_path") or var)
                fld = fields.get(fp)
                if fld is None or not (fld.value or "").strip():
                    _add(reasons, "MISSING_CITATION")
                    ok = False
                    continue
                if not any(len(c.exact_quote.strip()) >= MIN_QUOTE_CHARS for c in fld.citations):
                    _add(reasons, "MISSING_CITATION")
                    ok = False
                if not _input_matches_field(spec, fld, specs):
                    _add(reasons, "VALUE_NOT_IN_QUOTE")
                    ok = False
        if calls:
            if not _step_numbers_match(
                [s.result for s in assessment.calculation_steps], [c.result for c in calls]
            ):
                ok = False  # bước 2
            last = calls[-1].result
            if _is_bool(last):  # bước 3 (FORMULA: code quyết, không đối chiếu kết luận của agent)
                if (
                    calls[-1].origin != "FORMULA"
                    and (last == "True") != (assessment.result == "DAT")
                    and assessment.result != "UNCERTAIN"
                ):
                    ok = False
            elif kind is CriterionKind.QUANTITATIVE:
                ok = False
        replay_ok = ok
        if not ok:
            _add(reasons, "REPLAY_MISMATCH")

    if reasons:
        return Verdict(AiResult.CAN_LAM_RO, reasons, cites, replayed, replay_ok)
    final = AiResult.DAT if assessment.result == "DAT" else AiResult.KHONG_DAT
    if formula and calls and calls[-1].origin == "FORMULA" and _is_bool(calls[-1].result):
        final = AiResult.DAT if calls[-1].result == "True" else AiResult.KHONG_DAT  # BR-21: code quyết
    if final is AiResult.DAT and not any(c.verified for c in cites):
        return Verdict(AiResult.CAN_LAM_RO, ["MISSING_CITATION"], cites, replayed, replay_ok)
    return Verdict(final, [], cites, replayed, replay_ok)


def _input_matches_field(spec: Mapping[str, object], fld: FieldOut, specs: Mapping[str, FieldSpec]) -> bool:
    """Giá trị đưa vào tool phải bằng giá trị đã chuẩn hoá của field có citation (cùng nguồn với quote)."""
    kind = str(spec.get("type"))
    value = spec.get("value")
    if kind == "bool" or not isinstance(value, str):
        return kind == "bool"
    try:
        field_pv = parse_value(specs[fld.key].type if fld.key in specs else fld.type, fld.value or "")
        input_pv = parse_value(kind, value)
    except (numbers.NumberUnparseable, numbers.DateUnparseable, ValueError):
        return False
    return field_pv.canonical() == input_pv.canonical()
