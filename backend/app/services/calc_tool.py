"""Tool tính toán an toàn cho Agent (INV-1, BR-07, DEC-037, DEC-048).

- Chỉ phân tích bằng `ast.parse(mode="eval")` rồi tự duyệt cây; không `eval`, không attribute,
  không subscript, không import, không lambda/comprehension, không keyword argument.
- Giá trị: `Decimal` (số/tiền/%), `bool`, `datetime.date`, list các giá trị đó. Không có float.
- Lỗi luôn là `CalcError` với `code`:
  `CALC_REJECTED` (biểu thức/tên không được phép), `CALC_TYPE_ERROR` (sai kiểu),
  `CALC_ERROR` (lỗi lúc tính: chia 0, ngày không tồn tại, danh sách rỗng).
- Cùng một hàm dùng cho Agent và cho phát lại (BR-06): kết quả so bằng `format_result`.
"""

from __future__ import annotations

import ast
import calendar
import re
from collections.abc import Callable, Mapping
from datetime import date
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext
from typing import Any, Literal, Union

__all__ = [
    "MAX_EXPRESSION_LEN",
    "CalcError",
    "Value",
    "coerce_inputs",
    "evaluate",
    "extract_constants",
    "format_result",
    "round_vnd",
]

MAX_EXPRESSION_LEN = 500
MAX_DEPTH = 100  # chặn RecursionError với biểu thức lồng sâu trong 500 ký tự
_DECIMAL_CONTEXT = Context(prec=40, rounding=ROUND_HALF_UP)
_VAR_RE = re.compile(r"^[a-z_][a-z0-9_]{0,39}$")

Value = Union[Decimal, bool, date, list["Value"]]  # noqa: UP007 — alias đệ quy
ErrorCode = Literal["CALC_REJECTED", "CALC_TYPE_ERROR", "CALC_ERROR"]


class CalcError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _reject(msg: str) -> CalcError:
    return CalcError("CALC_REJECTED", msg)


def _type_error(msg: str) -> CalcError:
    return CalcError("CALC_TYPE_ERROR", msg)


def _runtime(msg: str) -> CalcError:
    return CalcError("CALC_ERROR", msg)


# ---------------- Kiểm kiểu ----------------


def _is_num(v: object) -> bool:
    return isinstance(v, Decimal)


def _num(v: Value, where: str) -> Decimal:
    if not isinstance(v, Decimal):
        raise _type_error(f"{where}: cần số, nhận {_type_name(v)}")
    return v


def _int(v: Value, where: str) -> int:
    d = _num(v, where)
    if d != d.to_integral_value():
        raise _type_error(f"{where}: cần số nguyên, nhận {format_result(d)}")
    return int(d)


def _date(v: Value, where: str) -> date:
    if not isinstance(v, date):
        raise _type_error(f"{where}: cần ngày, nhận {_type_name(v)}")
    return v


def _bool(v: Value, where: str) -> bool:
    if not isinstance(v, bool):
        raise _type_error(f"{where}: cần đúng/sai, nhận {_type_name(v)}")
    return v


def _type_name(v: object) -> str:
    if isinstance(v, bool):
        return "đúng/sai"
    if isinstance(v, Decimal):
        return "số"
    if isinstance(v, date):
        return "ngày"
    if isinstance(v, list):
        return "danh sách"
    return type(v).__name__


# ---------------- Tiền ----------------


def round_vnd(x: Decimal) -> Decimal:
    """Làm tròn đến đồng, ROUND_HALF_UP (DEC-036): 0.5 → 1, 2.5 → 3, -0.5 → -1."""
    if not isinstance(x, Decimal) or isinstance(x, bool):
        raise _type_error("round_vnd: cần số")
    return x.quantize(Decimal(1), rounding=ROUND_HALF_UP) + Decimal(0)


# ---------------- Hàm ngày ----------------


def _add_months(d: date, months: int) -> date:
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    if not 1 <= year <= 9999:
        raise _runtime("ngày vượt phạm vi")
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last))


def _years_between(a: date, b: date) -> int:
    if b < a:
        return -_years_between(b, a)
    years = b.year - a.year
    if (b.month, b.day) < (a.month, a.day):
        years -= 1
    return years


# ---------------- Hàm cho phép ----------------


def _flatten_args(name: str, args: list[Value]) -> list[Value]:
    if len(args) == 1 and isinstance(args[0], list):
        items = args[0]
    else:
        items = args
    if any(isinstance(i, list) for i in items):
        raise _type_error(f"{name}: không nhận danh sách lồng nhau")
    return items


def _f_sum(args: list[Value]) -> Value:
    items = _flatten_args("sum", args)
    return sum((_num(i, "sum") for i in items), Decimal(0))


def _f_avg(args: list[Value]) -> Value:
    items = _flatten_args("avg", args)
    if not items:
        raise _runtime("avg: danh sách rỗng")
    total = sum((_num(i, "avg") for i in items), Decimal(0))
    return total / Decimal(len(items))


def _f_minmax(name: str, pick: Callable[[list[Any]], Any]) -> Callable[[list[Value]], Value]:
    def f(args: list[Value]) -> Value:
        items = _flatten_args(name, args)
        if not items:
            raise _runtime(f"{name}: danh sách rỗng")
        if all(isinstance(i, date) for i in items):
            return pick([_date(i, name) for i in items])  # type: ignore[no-any-return]
        return pick([_num(i, name) for i in items])  # type: ignore[no-any-return]

    return f


def _arity(name: str, args: list[Value], n: int) -> None:
    if len(args) != n:
        raise _reject(f"{name}: cần đúng {n} tham số")


def _f_round_vnd(args: list[Value]) -> Value:
    _arity("round_vnd", args, 1)
    return round_vnd(_num(args[0], "round_vnd"))


def _f_abs(args: list[Value]) -> Value:
    _arity("abs", args, 1)
    return abs(_num(args[0], "abs"))


def _f_date(args: list[Value]) -> Value:
    _arity("date", args, 3)
    y, m, d = (_int(a, "date") for a in args)
    try:
        return date(y, m, d)
    except ValueError as e:
        raise _runtime(f"date: ngày không tồn tại ({d}/{m}/{y})") from e


def _f_days_between(args: list[Value]) -> Value:
    _arity("days_between", args, 2)
    a, b = _date(args[0], "days_between"), _date(args[1], "days_between")
    return Decimal((b - a).days)


def _f_add_days(args: list[Value]) -> Value:
    _arity("add_days", args, 2)
    d, n = _date(args[0], "add_days"), _int(args[1], "add_days")
    try:
        return date.fromordinal(d.toordinal() + n)
    except (ValueError, OverflowError) as e:
        raise _runtime("add_days: ngày vượt phạm vi") from e


def _f_add_months(args: list[Value]) -> Value:
    _arity("add_months", args, 2)
    return _add_months(_date(args[0], "add_months"), _int(args[1], "add_months"))


def _f_add_years(args: list[Value]) -> Value:
    _arity("add_years", args, 2)
    return _add_months(_date(args[0], "add_years"), 12 * _int(args[1], "add_years"))


def _f_years_between(args: list[Value]) -> Value:
    _arity("years_between", args, 2)
    return Decimal(_years_between(_date(args[0], "years_between"), _date(args[1], "years_between")))


FUNCTIONS: dict[str, Callable[[list[Value]], Value]] = {
    "sum": _f_sum,
    "avg": _f_avg,
    "min": _f_minmax("min", min),
    "max": _f_minmax("max", max),
    "round_vnd": _f_round_vnd,
    "abs": _f_abs,
    "date": _f_date,
    "days_between": _f_days_between,
    "add_days": _f_add_days,
    "add_months": _f_add_months,
    "add_years": _f_add_years,
    "years_between": _f_years_between,
}

# ---------------- Duyệt AST ----------------

_ARITH: dict[type[ast.operator], Callable[[Decimal, Decimal], Decimal]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
}
_CMP: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
}


class _Evaluator:
    def __init__(self, source: str, inputs: Mapping[str, Value]) -> None:
        self.source = source
        self.inputs = inputs
        self.depth = 0

    def eval(self, node: ast.AST) -> Value:
        method = getattr(self, f"_e_{type(node).__name__}", None)
        if method is None:
            raise _reject(f"không cho phép cú pháp {type(node).__name__}")
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise _reject(f"biểu thức lồng quá {MAX_DEPTH} tầng")
        try:
            result: Value = method(node)
        finally:
            self.depth -= 1
        return result

    def _e_Expression(self, node: ast.Expression) -> Value:
        return self.eval(node.body)

    def _e_Constant(self, node: ast.Constant) -> Value:
        if isinstance(node.value, bool):
            return node.value
        if isinstance(node.value, int | float) and not isinstance(node.value, complex):
            literal = ast.get_source_segment(self.source, node) or repr(node.value)
            if not re.fullmatch(r"\d+(\.\d+)?", literal):
                raise _reject(f"hằng số không hợp lệ: {literal}")
            return Decimal(literal)
        raise _reject("chỉ cho phép hằng số dạng số")

    def _e_Name(self, node: ast.Name) -> Value:
        if node.id in self.inputs:
            return self.inputs[node.id]
        raise _reject(f"biến không có trong inputs: {node.id}")

    def _e_List(self, node: ast.List) -> Value:
        return [self.eval(e) for e in node.elts]

    def _e_UnaryOp(self, node: ast.UnaryOp) -> Value:
        v = self.eval(node.operand)
        if isinstance(node.op, ast.Not):
            return not _bool(v, "not")
        if isinstance(node.op, ast.USub):
            return -_num(v, "dấu trừ")
        if isinstance(node.op, ast.UAdd):
            return _num(v, "dấu cộng")
        raise _reject("toán tử một ngôi không được phép")

    def _e_BinOp(self, node: ast.BinOp) -> Value:
        op = _ARITH.get(type(node.op))
        if op is None:
            raise _reject(f"toán tử không được phép: {type(node.op).__name__}")
        a = _num(self.eval(node.left), "phép tính")
        b = _num(self.eval(node.right), "phép tính")
        if isinstance(node.op, ast.Div) and b == 0:
            raise _runtime("chia cho 0")
        try:
            return op(a, b)
        except InvalidOperation as e:  # pragma: no cover
            raise _runtime("phép tính không hợp lệ") from e

    def _e_BoolOp(self, node: ast.BoolOp) -> Value:
        values = [_bool(self.eval(v), "and/or") for v in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)

    def _e_Compare(self, node: ast.Compare) -> Value:
        left = self.eval(node.left)
        for op, right_node in zip(node.ops, node.comparators, strict=True):
            fn = _CMP.get(type(op))
            if fn is None:
                raise _reject(f"phép so sánh không được phép: {type(op).__name__}")
            right = self.eval(right_node)
            if not self._comparable(left, right, isinstance(op, ast.Eq | ast.NotEq)):
                raise _type_error(f"không so sánh được {_type_name(left)} với {_type_name(right)}")
            if not fn(left, right):
                return False
            left = right
        return True

    @staticmethod
    def _comparable(a: Value, b: Value, equality: bool) -> bool:
        if isinstance(a, bool) or isinstance(b, bool):
            return equality and isinstance(a, bool) and isinstance(b, bool)
        if isinstance(a, Decimal) and isinstance(b, Decimal):
            return True
        return isinstance(a, date) and isinstance(b, date)

    def _e_Call(self, node: ast.Call) -> Value:
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            name = node.func.id if isinstance(node.func, ast.Name) else type(node.func).__name__
            raise _reject(f"hàm không được phép: {name}")
        if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
            raise _reject("không cho phép tham số đặt tên hoặc *args")
        args = [self.eval(a) for a in node.args]
        return FUNCTIONS[node.func.id](args)


def _parse(expression: str) -> ast.Expression:
    if not isinstance(expression, str) or not expression.strip():
        raise _reject("biểu thức rỗng")
    if len(expression) > MAX_EXPRESSION_LEN:
        raise _reject(f"biểu thức dài hơn {MAX_EXPRESSION_LEN} ký tự")
    try:
        return ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise _reject(f"cú pháp sai: {e.msg}") from e
    except (RecursionError, MemoryError) as e:
        raise _reject("biểu thức lồng quá sâu") from e


def evaluate(expression: str, inputs: Mapping[str, Value]) -> Value:
    """Tính biểu thức với `inputs` đã chuẩn hoá (xem `coerce_inputs`)."""
    tree = _parse(expression)
    for name, v in inputs.items():
        if isinstance(v, float):  # INV-3
            raise _type_error(f"input {name} là float")
    with localcontext(_DECIMAL_CONTEXT):
        return _Evaluator(expression, inputs).eval(tree)


# ---------------- Chuẩn hoá vào/ra ----------------

InputType = Literal["money", "number", "percent", "date", "bool"]


def coerce_inputs(raw: Mapping[str, Mapping[str, object]]) -> dict[str, Value]:
    """`tool_calls.inputs` (docs/06) → giá trị cho `evaluate`.

    `{"dt": {"type": "money", "value": "723967659425.6666"}, "ngay": {"type": "date", "value": "2025-03-12"}}`
    Giá trị số phải là chuỗi Decimal (không float); ngày phải ISO `YYYY-MM-DD`.
    """
    out: dict[str, Value] = {}
    for name, spec in raw.items():
        if not _VAR_RE.fullmatch(name) or name in FUNCTIONS:
            raise _reject(f"tên biến không hợp lệ: {name}")
        kind, value = spec.get("type"), spec.get("value")
        if not isinstance(value, str):
            raise _type_error(f"{name}: giá trị phải là chuỗi (không float)")
        if kind in ("money", "number", "percent"):
            if not re.fullmatch(r"-?\d+(\.\d+)?", value):
                raise _type_error(f"{name}: số không hợp lệ")
            out[name] = Decimal(value)
        elif kind == "date":
            m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
            if not m:
                raise _type_error(f"{name}: ngày phải dạng YYYY-MM-DD")
            try:
                out[name] = date(int(m[1]), int(m[2]), int(m[3]))
            except ValueError as e:
                raise _type_error(f"{name}: ngày không tồn tại") from e
        elif kind == "bool":
            if value not in ("true", "false"):
                raise _type_error(f"{name}: đúng/sai phải là 'true'/'false'")
            out[name] = value == "true"
        else:
            raise _type_error(f"{name}: kiểu không hỗ trợ: {kind}")
    return out


def format_result(v: Value) -> str:
    """Chuỗi chuẩn để lưu `tool_calls.result` và so khi phát lại."""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, Decimal):
        n = v.normalize() + Decimal(0)
        return format(n, "f")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, list):
        return "[" + ", ".join(format_result(i) for i in v) + "]"
    raise _type_error(f"kết quả không hỗ trợ: {type(v).__name__}")


def extract_constants(expression: str) -> list[Decimal]:
    """Hằng số dạng số trong biểu thức theo thứ tự xuất hiện (BR-06 bước 6)."""
    tree = _parse(expression)
    consts: list[tuple[int, int, Decimal]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int | float)
            and not isinstance(node.value, bool)
        ):
            literal = ast.get_source_segment(expression, node) or repr(node.value)
            if re.fullmatch(r"\d+(\.\d+)?", literal):
                consts.append((node.lineno, node.col_offset, Decimal(literal)))
    return [c for _, _, c in sorted(consts, key=lambda x: (x[0], x[1]))]
