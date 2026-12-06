"""Dữ liệu đầu vào cho bộ sinh Excel — dataclass thuần để test không cần DB."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.models.enums import AiResult, ExpertResult

DAT = "ĐẠT"
KHONG_DAT = "KHÔNG ĐẠT"
CAN_LAM_RO = "CẦN LÀM RÕ"


@dataclass(frozen=True)
class Row:
    """Một dòng tiêu chí của một mẫu cho một nhà thầu. `ai_result=None` = chưa có đánh giá."""

    code: str
    title: str
    requirement: str = ""
    is_group: bool = False
    depth: int = 0
    mandatory: bool = True
    ai_result: AiResult | None = None
    ai_reason: str = ""
    reason_codes: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()  # "file — tr. N"
    expert_result: ExpertResult | None = None
    expert_comment: str | None = None
    fields: tuple[tuple[str, str], ...] = ()  # (key, value) đã trích; bảng Mẫu 02/02B lấy từ đây

    @property
    def is_leaf(self) -> bool:
        return not self.is_group


@dataclass(frozen=True)
class BidderReport:
    name: str
    tax_code: str | None
    rows: tuple[Row, ...] = field(default_factory=tuple)
    rows02: tuple[Row, ...] = field(default_factory=tuple)  # tiêu chí Mẫu 02 (rỗng = không xuất Mẫu 02)
    rows02b: tuple[Row, ...] = field(default_factory=tuple)  # tiêu chí Mẫu 02B (rỗng = không xuất)


@dataclass(frozen=True)
class PackageReport:
    code: str
    name: str
    is_draft: bool
    generated_at: datetime
    bidders: tuple[BidderReport, ...] = field(default_factory=tuple)
