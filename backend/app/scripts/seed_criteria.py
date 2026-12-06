"""Seed bộ tiêu chí mẫu "Hàng hóa CNTT — Mẫu 01, 02, 02B" (docs/15, TASK-012, TASK-022, TASK-024).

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

TEMPLATE_NAME = "Hàng hóa CNTT — Mẫu 01, 02, 02B"
_F, _K = CriteriaForm.MAU_01, CriterionKind


def _row(code: str, title: str, kind: CriterionKind, parent: str | None = None, **kw: object) -> CriterionIn:
    return CriterionIn(form=_F, code=code, parent_code=parent, title=title, kind=kind, **kw)


def _row02(
    code: str, title: str, kind: CriterionKind, parent: str | None = None, **kw: object
) -> CriterionIn:
    return CriterionIn(form=CriteriaForm.MAU_02, code=code, parent_code=parent, title=title, kind=kind, **kw)


def _contract_fields(n: int) -> list[ParamField]:
    """Một hợp đồng tương tự: khoá `hd<N>_…` để Excel Mẫu 02 gom thành bảng (DEC-073)."""
    return [
        ParamField(key=f"hd{n}_ten", label=f"Hợp đồng {n}: tên", type=FieldType.TEXT, required=n == 1),
        ParamField(
            key=f"hd{n}_ben_giao", label=f"Hợp đồng {n}: chủ đầu tư", type=FieldType.TEXT, required=False
        ),
        ParamField(
            key=f"hd{n}_nam", label=f"Hợp đồng {n}: năm hoàn thành", type=FieldType.TEXT, required=False
        ),
        ParamField(
            key=f"hd{n}_gia_tri", label=f"Hợp đồng {n}: giá trị", type=FieldType.MONEY, required=n == 1
        ),
    ]


def _row02b(
    code: str, title: str, kind: CriterionKind, parent: str | None = None, **kw: object
) -> CriterionIn:
    return CriterionIn(form=CriteriaForm.MAU_02B, code=code, parent_code=parent, title=title, kind=kind, **kw)


_PERSON_LABELS = {
    "ho_ten": ("họ và tên", FieldType.TEXT),
    "cccd": ("số CCCD/CMND", FieldType.TEXT),
    "trinh_do": ("trình độ chuyên môn", FieldType.TEXT),
    "chung_chi": ("chứng chỉ", FieldType.TEXT),
    "so_nam_kn": ("số năm kinh nghiệm", FieldType.NUMBER),
    "sdt": ("điện thoại", FieldType.TEXT),
    "email": ("email", FieldType.TEXT),
}
_HISTORY_LABELS = {"thoi_gian": "thời gian", "don_vi": "đơn vị công tác", "vi_tri": "vị trí / công việc"}


def _person_fields(n: int, history: int = 3) -> list[ParamField]:
    """Một nhân sự đề xuất: khoá `ns<N>_…` và quá trình công tác `ns<N>_ct<M>_…` cho Excel Mẫu 02B (DEC-075)."""
    out = [
        ParamField(
            key=f"ns{n}_{attr}",
            label=f"Nhân sự {n}: {label}",
            type=kind,
            required=attr in ("ho_ten", "so_nam_kn"),
        )
        for attr, (label, kind) in _PERSON_LABELS.items()
    ]
    out += [
        ParamField(
            key=f"ns{n}_ct{m}_{attr}",
            label=f"Nhân sự {n}, công tác {m}: {label}",
            type=FieldType.TEXT,
            required=False,
        )
        for m in range(1, history + 1)
        for attr, label in _HISTORY_LABELS.items()
    ]
    return out


def _position(code: str, title: str, requirement: str) -> CriterionIn:
    return _row02b(
        code,
        title,
        _K.QUANTITATIVE,
        "1",
        requirement=requirement
        + " Trích họ tên, số CCCD, trình độ, chứng chỉ, số năm kinh nghiệm, liên hệ và quá trình công tác "
        "của nhân sự đề xuất, mỗi giá trị kèm trích dẫn.",
        params=CriterionParams(
            fields=[
                ParamField(key="so_nam_kn_yc", label="Số năm kinh nghiệm tối thiểu", type=FieldType.NUMBER),
                *_person_fields(1),
            ],
            formula="ns1_so_nam_kn >= so_nam_kn_yc",
        ),
    )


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

ITEMS += [
    _row02("1", "Năng lực tài chính", _K.GROUP),
    _row02(
        "1.1",
        "Doanh thu bình quân hằng năm",
        _K.QUANTITATIVE,
        "1",
        requirement="Doanh thu bình quân hằng năm trong các năm gần nhất không thấp hơn mức yêu cầu của E-HSMT.",
        params=CriterionParams(
            fields=[
                ParamField(key="doanh_thu_bq", label="Doanh thu bình quân", type=FieldType.MONEY),
                ParamField(key="doanh_thu_yc", label="Doanh thu tối thiểu yêu cầu", type=FieldType.MONEY),
            ],
            formula="doanh_thu_bq >= doanh_thu_yc",
        ),
    ),
    _row02("2", "Kinh nghiệm", _K.GROUP),
    _row02(
        "2.1",
        "Hợp đồng tương tự",
        _K.QUANTITATIVE,
        "2",
        requirement=(
            "Số hợp đồng tương tự đã hoàn thành và tổng giá trị đáp ứng yêu cầu của E-HSMT. "
            "Trích từng hợp đồng (tối đa 3) kèm trích dẫn."
        ),
        params=CriterionParams(
            fields=[
                ParamField(key="so_hd_yc", label="Số hợp đồng tương tự tối thiểu", type=FieldType.NUMBER),
                ParamField(key="gia_tri_yc", label="Giá trị tối thiểu mỗi hợp đồng", type=FieldType.MONEY),
                *_contract_fields(1),
                *_contract_fields(2),
                *_contract_fields(3),
            ],
        ),
    ),
]

ITEMS += [
    _row02b("1", "Nhân sự chủ chốt", _K.GROUP),
    _position(
        "1.1",
        "Chủ nhiệm dự án",
        "01 người; tốt nghiệp đại học chuyên ngành CNTT trở lên; số năm kinh nghiệm quản lý dự án CNTT "
        "không ít hơn yêu cầu của E-HSMT; có chứng chỉ quản lý dự án (nếu E-HSMT yêu cầu).",
    ),
    _position(
        "1.2",
        "Kỹ sư triển khai, lắp đặt",
        "01 người; tốt nghiệp đại học chuyên ngành CNTT/điện tử viễn thông; số năm kinh nghiệm không ít hơn "
        "yêu cầu của E-HSMT; có chứng chỉ của hãng sản xuất thiết bị chào thầu (nếu E-HSMT yêu cầu).",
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
