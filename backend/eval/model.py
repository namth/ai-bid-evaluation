"""Dữ liệu quan sát (kết quả hệ thống) và nhãn cho một tiêu chí của một nhà thầu."""

from __future__ import annotations

from dataclasses import dataclass, field

RESULTS = ("DAT", "KHONG_DAT", "CAN_LAM_RO", "PENDING")


@dataclass(frozen=True)
class FieldObs:
    value: str
    verified: bool  # có citation `quote_verified` cho trường này


@dataclass(frozen=True)
class Item:
    bidder: str
    form: str  # MAU_01 / MAU_02 / MAU_02B
    code: str
    ai_result: str  # một trong RESULTS; chưa có đánh giá = PENDING
    citations_verified: tuple[bool, ...] = ()
    fields: dict[str, FieldObs] = field(default_factory=dict)


@dataclass(frozen=True)
class Label:
    result: str  # DAT / KHONG_DAT
    # key → giá trị đúng; None = hồ sơ KHÔNG có trường này (trích ra là bịa)
    fields: dict[str, str | None] = field(default_factory=dict)


Labels = dict[tuple[str, str, str], Label]  # (bidder, form, code) → nhãn


def parse_labels(raw: dict[str, object]) -> Labels:
    """`{"bidders": {"<tên>": {"MAU_01": {"1.1": {"result": "DAT", "fields": {...}}}}}}`."""
    out: Labels = {}
    bidders = raw.get("bidders")
    if not isinstance(bidders, dict):
        raise ValueError("Nhãn thiếu khoá 'bidders'")
    for bidder, forms in bidders.items():
        if not isinstance(forms, dict):
            raise ValueError(f"Nhãn của nhà thầu #{bidder!r} phải là object")
        for form, codes in forms.items():
            if not isinstance(codes, dict):
                raise ValueError(f"Nhãn {form} phải là object")
            for code, lab in codes.items():
                if not isinstance(lab, dict) or lab.get("result") not in ("DAT", "KHONG_DAT"):
                    raise ValueError(f"Nhãn {form} {code}: 'result' phải là DAT hoặc KHONG_DAT")
                fields = lab.get("fields") or {}
                if not isinstance(fields, dict):
                    raise ValueError(f"Nhãn {form} {code}: 'fields' phải là object")
                out[(str(bidder), str(form), str(code))] = Label(
                    result=str(lab["result"]),
                    fields={str(k): (None if v is None else str(v)) for k, v in fields.items()},
                )
    return out
