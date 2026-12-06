"""KẾT LUẬN từng mẫu tính bằng code (BR-11) — phải khớp công thức Excel ở `mau01.py` (TC-21).

Chưa có đánh giá (`ai_result is None`) hoặc PENDING được coi như CẦN LÀM RÕ (không bao giờ tự ĐẠT).
"""

from __future__ import annotations

from collections.abc import Iterable

from app.models.enums import AiResult, ExpertResult
from app.services.excel.model import CAN_LAM_RO, DAT, KHONG_DAT, Row


def is_unclear(row: Row) -> bool:
    return row.ai_result in (None, AiResult.CAN_LAM_RO, AiResult.PENDING)


def auto_conclusion(rows: Iterable[Row]) -> str:
    leaves = [r for r in rows if r.is_leaf]
    if any(r.mandatory and r.ai_result is AiResult.KHONG_DAT for r in leaves):
        return KHONG_DAT
    if any(is_unclear(r) for r in leaves):
        return CAN_LAM_RO
    return DAT


def expert_conclusion(rows: Iterable[Row]) -> str:
    if any(r.is_leaf and r.mandatory and r.expert_result is ExpertResult.KHONG_DAT for r in rows):
        return KHONG_DAT
    return DAT
