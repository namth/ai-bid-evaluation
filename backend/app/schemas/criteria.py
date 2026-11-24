"""Schema bộ tiêu chí và `params` (docs/06, DEC-050, BR-21)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.models.enums import CriteriaForm, CriterionKind


class FieldType(StrEnum):
    MONEY = "money"
    NUMBER = "number"
    PERCENT = "percent"
    DATE = "date"
    TEXT = "text"
    BOOL = "bool"


class ParamField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    label: Annotated[str, Field(min_length=1, max_length=200)]
    type: FieldType
    required: bool = True


class CriterionParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: Annotated[list[ParamField], Field(max_length=30)] = []
    formula: Annotated[str | None, Field(max_length=500)] = None

    @field_validator("fields")
    @classmethod
    def _unique_keys(cls, v: list[ParamField]) -> list[ParamField]:
        keys = [f.key for f in v]
        if len(set(keys)) != len(keys):
            raise ValueError("Khoá trường (key) bị trùng")
        return v

    @field_validator("formula")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return (v.strip() or None) if v is not None else None


def _strip_required(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Không được để trống")
    return v


Code = Annotated[str, Field(max_length=20, pattern=r"^\s*\d+(\.\d+)*\s*$"), AfterValidator(_strip_required)]


class CriterionIn(BaseModel):
    """Một dòng tiêu chí. `id` có → giữ nguyên bản ghi (khoá ngoại ổn định); không có → tạo mới."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    form: CriteriaForm
    code: Code
    parent_code: str | None = None  # `code` của dòng GROUP cha trong cùng `form`
    title: Annotated[str, Field(max_length=2000), AfterValidator(_strip_required)]
    requirement: Annotated[str, Field(max_length=10000)] = ""
    kind: CriterionKind
    params: CriterionParams | None = None
    requires_visual: bool = False
    mandatory: bool = True


class CriterionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    form: CriteriaForm
    code: str
    parent_code: str | None
    title: str
    requirement: str
    kind: CriterionKind
    params: CriterionParams | None
    requires_visual: bool
    mandatory: bool


class CriteriaSetOut(BaseModel):
    id: uuid.UUID
    name: str
    is_template: bool
    source_set_id: uuid.UUID | None
    package_id: uuid.UUID | None
    locked_at: datetime | None
    items: list[CriterionOut]


class CriteriaSetBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    source_set_id: uuid.UUID | None
    item_count: int
    created_at: datetime


class CriteriaSetList(BaseModel):
    items: list[CriteriaSetBrief]


class CriteriaSetCreate(BaseModel):
    """Tạo bộ mẫu mới; có `source_set_id` thì nhân bản sâu từ bộ mẫu đó."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=255), AfterValidator(_strip_required)]
    source_set_id: uuid.UUID | None = None


class CriteriaSetUpdate(BaseModel):
    """PUT thay toàn bộ cây; `name` không gửi thì giữ nguyên."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=255), AfterValidator(_strip_required)] | None = None
    items: Annotated[list[CriterionIn], Field(max_length=2000)]
