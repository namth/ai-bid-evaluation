"""Schema gói thầu, nhà thầu, phân công (docs/07 — /packages)."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.models.enums import PackageStatus, StepQueue, StepStatus, StepType

_TAX_CODE_RE = re.compile(r"^\d{10}(-\d{3})?$")


def _non_empty(label: str) -> Any:
    def check(v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(f"{label} không được để trống")
        return v

    return AfterValidator(check)


PackageCode = Annotated[str, Field(max_length=50), _non_empty("Mã gói thầu")]
PackageName = Annotated[str, Field(max_length=500), _non_empty("Tên gói thầu")]
BidderName = Annotated[str, Field(max_length=500), _non_empty("Tên nhà thầu")]


def _tax_code(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if not _TAX_CODE_RE.fullmatch(v):
        raise ValueError("Mã số thuế phải gồm 10 chữ số, có thể kèm -XXX")
    return v


def _price(v: object) -> int | None:
    """Tiền là số nguyên đồng (INV-3): nhận int hoặc chuỗi số; không nhận float/bool."""
    if v is None:
        return None
    if isinstance(v, bool) or isinstance(v, float):
        raise ValueError("Giá phải là số nguyên (đồng)")
    if isinstance(v, str) and re.fullmatch(r"\d{1,18}", v.strip()):
        return int(v.strip())
    if isinstance(v, int) and 0 <= v < 10**18:
        return v
    raise ValueError("Giá phải là số nguyên không âm (đồng)")


class BidderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: BidderName
    tax_code: str | None = None
    bid_price_vnd: int | None = None

    _tax = field_validator("tax_code")(_tax_code)
    _price = field_validator("bid_price_vnd", mode="before")(_price)


class BidderUpdate(BaseModel):
    """PATCH: chỉ trường được gửi mới đổi (kể cả đặt về null)."""

    model_config = ConfigDict(extra="forbid")

    name: BidderName | None = None
    tax_code: str | None = None
    bid_price_vnd: int | None = None

    _tax = field_validator("tax_code")(_tax_code)
    _price = field_validator("bid_price_vnd", mode="before")(_price)


class BidderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    tax_code: str | None
    bid_price_vnd: int | None
    created_at: datetime

    @field_serializer("bid_price_vnd")
    def _money_as_string(self, v: int | None) -> str | None:
        return None if v is None else str(v)


class PackageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: PackageCode
    name: PackageName
    closing_date: date | None = None
    template_set_id: uuid.UUID | None = None


class PackageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: PackageCode | None = None
    name: PackageName | None = None
    closing_date: date | None = None


class PackageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    closing_date: date | None
    status: PackageStatus
    criteria_set_id: uuid.UUID | None
    return_reason: str | None
    completed_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class PackageListItem(PackageOut):
    bidder_count: int


class PackageList(BaseModel):
    items: list[PackageListItem]
    total: int
    page: int
    page_size: int


class StepProgress(BaseModel):
    total: int = 0
    pending: int = 0
    running: int = 0
    done: int = 0
    loi: int = 0


class PackageDetail(PackageOut):
    bidders: list[BidderOut]
    assigned_user_ids: list[uuid.UUID]
    progress: StepProgress


class AssignmentsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_ids: list[uuid.UUID] = Field(max_length=200)


class AssignmentsOut(BaseModel):
    user_ids: list[uuid.UUID]


class ReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=2000)


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    step_type: StepType
    queue: StepQueue
    step_key: str
    document_id: uuid.UUID | None
    bidder_id: uuid.UUID | None
    criterion_id: uuid.UUID | None
    status: StepStatus
    attempts: int
    last_error: str | None
    run_after: datetime
    started_at: datetime | None
    finished_at: datetime | None


class StepList(BaseModel):
    items: list[StepOut]
