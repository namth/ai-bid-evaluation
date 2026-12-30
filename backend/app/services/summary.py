"""Tổng hợp so sánh nhà thầu (BR-13, BR-17) — tính bằng code `int`, phải khớp công thức TongHop.xlsx (TC-23).

Hàm thuần trên `PackageReport` để test không cần DB; API và Excel cùng dùng.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from app.models.enums import AiResult, ExpertResult
from app.services.calc_tool import round_vnd
from app.services.excel.conclusions import expert_conclusion, is_unclear
from app.services.excel.model import CAN_LAM_RO, DAT, KHONG_DAT, BidderReport, PackageReport, Row
from app.services.numbers import parse_vn_number

PRICE_KEY = "gia_du_thau"  # BR-22: giá trích từ Đơn dự thầu kèm citation
FORMS = ("MAU_01", "MAU_02", "MAU_02B")


@dataclass(frozen=True)
class BidderSummary:
    index: int  # thứ tự gốc (1-based) trong gói — khoá nối sang sheet ChiTiet
    name: str
    tax_code: str | None
    bid_price_vnd: int | None
    conclusions: dict[str, str]  # form → KẾT LUẬN chuyên gia; chỉ các mẫu gói có tiêu chí
    fail_count: int
    unclear_count: int
    responsive: bool
    price_rank: int | None


@dataclass(frozen=True)
class PackageSummary:
    forms: tuple[str, ...]
    bidders: tuple[BidderSummary, ...]  # đã sắp theo xếp hạng giá, nhà thầu không xếp hạng ở cuối
    min_price_vnd: int | None
    avg_price_vnd: int | None


def rows_by_form(b: BidderReport) -> dict[str, tuple[Row, ...]]:
    return {"MAU_01": b.rows, "MAU_02": b.rows02, "MAU_02B": b.rows02b}


def final_result(row: Row) -> str:
    """KQ cuối của tiêu chí lá: KQ chuyên gia nếu đã ghi, ngược lại KQ tự động (chưa có = CẦN LÀM RÕ)."""
    if row.expert_result is not None:
        return DAT if row.expert_result is ExpertResult.DAT else KHONG_DAT
    if is_unclear(row):
        return CAN_LAM_RO
    return KHONG_DAT if row.ai_result is AiResult.KHONG_DAT else DAT


def extracted_price(b: BidderReport) -> int | None:
    """Giá dự thầu trích có citation (field `gia_du_thau` ở bất kỳ tiêu chí nào); không đọc được → None."""
    for rows in rows_by_form(b).values():
        for row in rows:
            for key, value in row.fields:
                if key != PRICE_KEY or not value.strip():
                    continue
                try:
                    amount = parse_vn_number(value)
                except (ValueError, ArithmeticError):
                    continue
                if amount >= 0:
                    return int(round_vnd(amount))
    return None


def summarize(report: PackageReport) -> PackageSummary:
    forms = tuple(f for f in FORMS if any(rows_by_form(b)[f] for b in report.bidders))
    base: list[BidderSummary] = []
    for i, b in enumerate(report.bidders, start=1):
        by_form = rows_by_form(b)
        leaves = [r for f in forms for r in by_form[f] if r.is_leaf]
        finals = [final_result(r) for r in leaves]
        conclusions = {f: expert_conclusion(by_form[f]) for f in forms}
        base.append(
            BidderSummary(
                index=i,
                name=b.name,
                tax_code=b.tax_code,
                bid_price_vnd=extracted_price(b),
                conclusions=conclusions,
                fail_count=finals.count(KHONG_DAT),
                unclear_count=finals.count(CAN_LAM_RO),
                responsive=bool(forms) and all(v == DAT for v in conclusions.values()),
                price_rank=None,
            )
        )
    priced = [s.bid_price_vnd for s in base if s.responsive and s.bid_price_vnd is not None]
    ranked: list[BidderSummary] = []
    for s in base:
        rank = None
        if s.responsive and s.bid_price_vnd is not None:
            rank = 1 + sum(1 for p in priced if p < s.bid_price_vnd)  # khớp COUNTIFS(...,"<"&giá)+1
        ranked.append(replace(s, price_rank=rank))
    ranked.sort(key=lambda s: (s.price_rank is None, s.price_rank or 0, s.index))
    avg = None
    if priced:
        avg = int(round_vnd(Decimal(sum(priced)) / Decimal(len(priced))))
    return PackageSummary(
        forms=forms,
        bidders=tuple(ranked),
        min_price_vnd=min(priced) if priced else None,
        avg_price_vnd=avg,
    )
