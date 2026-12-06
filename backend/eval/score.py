"""Chấm điểm (TC-35, DEC-063): độ chính xác theo mẫu, chấp nhận / bị đánh dấu / sai, giá trị bịa ra."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.services.numbers import NumberUnparseable, parse_vn_number
from eval.model import Item, Labels

# TC-35
THRESHOLDS = {"MAU_01": Decimal("0.85"), "MAU_02": Decimal("0.75"), "MAU_02B": Decimal("0.75")}
DECIDED = ("DAT", "KHONG_DAT")


@dataclass
class FormScore:
    labeled: int = 0
    correct: int = 0
    accepted: int = 0  # AI ra DAT/KHONG_DAT đúng nhãn
    flagged: int = 0  # AI ra CẦN LÀM RÕ/PENDING — người duyệt sẽ xem
    wrong: int = 0  # AI ra DAT/KHONG_DAT sai nhãn — nguy hiểm nhất
    wrong_codes: list[tuple[str, str]] = field(default_factory=list)  # (nhà thầu, mã)

    @property
    def accuracy(self) -> Decimal:
        return Decimal(self.correct) / Decimal(self.labeled) if self.labeled else Decimal(0)


@dataclass
class FieldScore:
    correct: int = 0
    wrong: int = 0  # có nhãn, trích ra giá trị khác
    fabricated: int = 0  # nhãn nói không có, hệ thống vẫn trích ra
    missing: int = 0  # có nhãn nhưng không trích được
    unverified: int = 0  # trích ra nhưng không có citation đã xác minh
    fabricated_keys: list[tuple[str, str, str]] = field(default_factory=list)  # (nhà thầu, mã, khoá)


@dataclass
class Score:
    forms: dict[str, FormScore]
    fields: FieldScore
    decided: int  # số tiêu chí AI ra DAT/KHONG_DAT
    decided_all_verified: int  # trong đó mọi citation đều quote_verified
    unlabeled: int  # quan sát không có nhãn (bỏ qua)
    missing_items: list[tuple[str, str, str]]  # (nhà thầu, mẫu, mã) có nhãn nhưng không có kết quả

    @property
    def verified_rate(self) -> Decimal:
        return Decimal(self.decided_all_verified) / Decimal(self.decided) if self.decided else Decimal(1)

    def passes(self) -> dict[str, bool]:
        out = {f: s.accuracy >= THRESHOLDS[f] for f, s in self.forms.items() if s.labeled}
        out["CITATION_VERIFIED_100"] = self.verified_rate == 1
        return out


def _norm(value: str) -> str:
    try:
        return str(parse_vn_number(value).normalize())
    except (NumberUnparseable, ArithmeticError, ValueError):
        return re.sub(r"\s+", " ", value).strip().casefold()


def score(items: list[Item], labels: Labels) -> Score:
    forms: dict[str, FormScore] = {}
    fs = FieldScore()
    decided = decided_ok = unlabeled = 0
    seen: set[tuple[str, str, str]] = set()
    for it in items:
        key = (it.bidder, it.form, it.code)
        lab = labels.get(key)
        if it.ai_result in DECIDED:
            decided += 1
            decided_ok += bool(it.citations_verified) and all(it.citations_verified)
        if lab is None:
            unlabeled += 1
            continue
        seen.add(key)
        s = forms.setdefault(it.form, FormScore())
        s.labeled += 1
        if it.ai_result == lab.result:
            s.correct += 1
            s.accepted += 1
        elif it.ai_result in DECIDED:
            s.wrong += 1
            s.wrong_codes.append((it.bidder, it.code))
        else:
            s.flagged += 1
        for k, expected in lab.fields.items():
            obs = it.fields.get(k)
            got = obs.value.strip() if obs else ""
            if expected is None:
                if got:
                    fs.fabricated += 1
                    fs.fabricated_keys.append((it.bidder, it.code, k))
                continue
            if not got:
                fs.missing += 1
            elif _norm(got) == _norm(expected):
                fs.correct += 1
            else:
                fs.wrong += 1
        fs.unverified += sum(1 for o in it.fields.values() if o.value.strip() and not o.verified)
    missing = sorted(labels.keys() - seen)
    for _b, f, _c in missing:
        forms.setdefault(f, FormScore()).labeled += 1  # thiếu kết quả = sai
    return Score(forms, fs, decided, decided_ok, unlabeled, missing)
