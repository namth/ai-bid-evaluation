"""Seed bộ tiêu chí mẫu "Hàng hóa CNTT — Mẫu 01" (docs/15, TASK-012).

    docker compose exec api python -m app.scripts.seed_criteria

Chạy lại an toàn: bộ cùng tên đã có thì không đổi gì. Nội dung là khung chung theo cấu trúc Mẫu 01
(đánh giá tính hợp lệ của E-HSDT); Admin rà và chỉnh theo mẫu của đơn vị trước khi dùng thật.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.db import Database
from app.models import CriteriaSet
from app.models.enums import CriteriaForm, CriterionKind
from app.schemas.criteria import CriterionIn, CriterionParams, FieldType, ParamField
from app.services import audit
from app.services.criteria import replace_items

TEMPLATE_NAME = "Hàng hóa CNTT — Mẫu 01"
_F, _K = CriteriaForm.MAU_01, CriterionKind


def _row(code: str, title: str, kind: CriterionKind, parent: str | None = None, **kw: object) -> CriterionIn:
    return CriterionIn(form=_F, code=code, parent_code=parent, title=title, kind=kind, **kw)


ITEMS: list[CriterionIn] = [
    _row("1", "Tính hợp lệ của đơn dự thầu", _K.GROUP),
    _row(
        "1.1",
        "Đơn dự thầu được ký, đóng dấu hợp lệ",
        _K.QUALITATIVE,
        "1",
        requirement="Đơn dự thầu theo Mẫu của E-HSMT, có chữ ký của người đại diện hợp pháp và đóng dấu (nếu có).",
        requires_visual=True,
    ),
    _row(
        "1.2",
        "Giá dự thầu không vượt giá gói thầu",
        _K.QUANTITATIVE,
        "1",
        requirement="Giá dự thầu ghi trong Đơn dự thầu không vượt giá gói thầu nêu trong E-HSMT.",
        params=CriterionParams(
            fields=[
                ParamField(key="gia_du_thau", label="Giá dự thầu", type=FieldType.MONEY),
                ParamField(key="gia_goi_thau", label="Giá gói thầu", type=FieldType.MONEY),
            ],
            formula="gia_du_thau <= gia_goi_thau",
        ),
    ),
    _row("2", "Hiệu lực và bảo đảm dự thầu", _K.GROUP),
    _row(
        "2.1",
        "Thời gian có hiệu lực của E-HSDT",
        _K.QUANTITATIVE,
        "2",
        requirement="E-HSDT có hiệu lực không ngắn hơn thời gian yêu cầu trong E-HSMT, tính từ thời điểm đóng thầu.",
        params=CriterionParams(
            fields=[
                ParamField(key="ngay_dong_thau", label="Ngày đóng thầu (E-HSMT)", type=FieldType.DATE),
                ParamField(key="hieu_luc_den", label="E-HSDT có hiệu lực đến ngày", type=FieldType.DATE),
                ParamField(key="hieu_luc_yeu_cau", label="Số ngày hiệu lực yêu cầu", type=FieldType.NUMBER),
            ],
            formula="days_between(ngay_dong_thau, hieu_luc_den) >= hieu_luc_yeu_cau",
        ),
    ),
    _row(
        "2.2",
        "Bảo đảm dự thầu hợp lệ",
        _K.QUALITATIVE,
        "2",
        requirement="Có bảo đảm dự thầu với giá trị, đồng tiền, thời hạn hiệu lực và đơn vị thụ hưởng đúng yêu cầu của E-HSMT.",
        requires_visual=True,
    ),
    _row("3", "Tư cách hợp lệ của nhà thầu", _K.GROUP),
    _row(
        "3.1",
        "Có đăng ký doanh nghiệp, hạch toán độc lập, không bị cấm tham gia thầu",
        _K.QUALITATIVE,
        "3",
        requirement="Nhà thầu có đăng ký thành lập, hoạt động hợp lệ; hạch toán tài chính độc lập; không bị cấm tham gia thầu.",
    ),
    _row(
        "3.2",
        "Thỏa thuận liên danh (nếu có)",
        _K.QUALITATIVE,
        "3",
        requirement="Trường hợp liên danh: có thỏa thuận liên danh đúng mẫu, nêu rõ thành viên đứng đầu và phân chia công việc.",
        mandatory=False,
    ),
]


async def seed(settings: Settings) -> bool:
    """True nếu vừa tạo, False nếu đã có."""
    db = Database.from_url(settings.DATABASE_URL)
    try:
        async with db.sessionmaker() as session:
            exists = await session.scalar(
                select(CriteriaSet.id).where(
                    CriteriaSet.name == TEMPLATE_NAME, CriteriaSet.is_template.is_(True)
                )
            )
            if exists:
                return False
            cs = CriteriaSet(name=TEMPLATE_NAME, is_template=True)
            session.add(cs)
            await session.flush()
            await replace_items(session, cs.id, ITEMS)
            await audit.record(
                session,
                actor_id=None,
                action="CRITERIA_SET_CREATED",
                entity="criteria_sets",
                entity_id=cs.id,
                after={"name": TEMPLATE_NAME, "source": "seed"},
            )
            await session.commit()
            return True
    finally:
        await db.dispose()


def main() -> int:
    created = asyncio.run(seed(get_settings()))
    print("Đã tạo bộ mẫu." if created else "Bộ mẫu đã có — không thay đổi gì.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
