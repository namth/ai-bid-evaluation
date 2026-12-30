"""/criteria-sets: bộ tiêu chí mẫu và bộ của gói (docs/07, BR-15, BR-21, SCR-09/10)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request, status
from sqlalchemy import func, select

from app.core.deps import AdminUser, CurrentUser, SessionDep, client_ip
from app.core.errors import AppError, ErrorCode
from app.models import CriteriaSet, Criterion, Package, PackageAssignment, User
from app.models.enums import PackageStatus, UserRole
from app.schemas.criteria import (
    CriteriaSetBrief,
    CriteriaSetCreate,
    CriteriaSetList,
    CriteriaSetOut,
    CriteriaSetUpdate,
)
from app.services import audit
from app.services.criteria import clone_template, load_items, replace_items, to_out

router = APIRouter(prefix="/criteria-sets", tags=["criteria-sets"])

_NOT_FOUND = AppError(ErrorCode.NOT_FOUND, "Không tìm thấy bộ tiêu chí")


async def _out(session: SessionDep, cs: CriteriaSet) -> CriteriaSetOut:
    return CriteriaSetOut(
        id=cs.id,
        name=cs.name,
        is_template=cs.is_template,
        source_set_id=cs.source_set_id,
        package_id=cs.package_id,
        locked_at=cs.locked_at,
        items=to_out(await load_items(session, cs.id)),
    )


async def _readable(session: SessionDep, user: User, set_id: uuid.UUID) -> CriteriaSet:
    """Bộ mẫu: A, C. Bộ của gói: theo phạm vi gói (A, L, C được phân công) — ngoài phạm vi → 404."""
    cs = await session.get(CriteriaSet, set_id)
    if cs is None:
        raise _NOT_FOUND
    if cs.is_template:
        if user.role is UserRole.LANH_DAO:
            raise AppError(ErrorCode.FORBIDDEN)
        return cs
    if user.role is UserRole.CHUYEN_VIEN:
        assigned = await session.scalar(
            select(PackageAssignment.user_id).where(
                PackageAssignment.package_id == cs.package_id, PackageAssignment.user_id == user.id
            )
        )
        if assigned is None:
            raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    return cs


@router.get("", response_model=CriteriaSetList)
async def list_templates(user: CurrentUser, session: SessionDep) -> CriteriaSetList:
    if user.role is UserRole.LANH_DAO:
        raise AppError(ErrorCode.FORBIDDEN)
    count = (
        select(func.count(Criterion.id))
        .where(Criterion.set_id == CriteriaSet.id)
        .correlate(CriteriaSet)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(CriteriaSet, count).where(CriteriaSet.is_template.is_(True)).order_by(CriteriaSet.name)
        )
    ).all()
    return CriteriaSetList(
        items=[
            CriteriaSetBrief(
                id=cs.id, name=cs.name, source_set_id=cs.source_set_id, item_count=n, created_at=cs.created_at
            )
            for cs, n in rows
        ]
    )


@router.post("", response_model=CriteriaSetOut, status_code=status.HTTP_201_CREATED)
async def create_template(
    body: CriteriaSetCreate, admin: AdminUser, session: SessionDep, request: Request
) -> CriteriaSetOut:
    if body.source_set_id is not None:
        cs = await clone_template(session, body.source_set_id, None, body.name)
        if cs is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR, details={"source_set_id": ["Không tìm thấy bộ tiêu chí mẫu"]}
            )
    else:
        cs = CriteriaSet(name=body.name, is_template=True)
        session.add(cs)
        await session.flush()
    await audit.record(
        session,
        actor_id=admin.id,
        action="CRITERIA_SET_CREATED",
        entity="criteria_sets",
        entity_id=cs.id,
        after={"name": cs.name, "source_set_id": str(body.source_set_id) if body.source_set_id else None},
        ip=client_ip(request),
    )
    await session.commit()
    return await _out(session, cs)


@router.get("/{set_id}", response_model=CriteriaSetOut)
async def get_criteria_set(set_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> CriteriaSetOut:
    return await _out(session, await _readable(session, user, set_id))


@router.put("/{set_id}", response_model=CriteriaSetOut)
async def put_criteria_set(
    set_id: uuid.UUID, body: CriteriaSetUpdate, user: CurrentUser, session: SessionDep, request: Request
) -> CriteriaSetOut:
    cs = await _readable(session, user, set_id)
    if cs.is_template:
        if user.role is not UserRole.ADMIN:
            raise AppError(ErrorCode.FORBIDDEN)
    else:
        if user.role is UserRole.LANH_DAO:
            raise AppError(ErrorCode.FORBIDDEN)
        package = await session.get(Package, cs.package_id, with_for_update=True)
        if package is None or package.status is not PackageStatus.DRAFT or cs.locked_at is not None:
            raise AppError(
                ErrorCode.INVALID_STATE,
                "Bộ tiêu chí của gói đã khoá, không sửa được",
                {"guard": "CRITERIA_LOCKED"},
            )
    before: dict[str, Any] = {
        "name": cs.name,
        "codes": sorted(c.code for c in await load_items(session, cs.id)),
    }
    if body.name is not None:
        cs.name = body.name
    await replace_items(session, cs.id, body.items)
    await audit.record(
        session,
        actor_id=user.id,
        action="CRITERIA_SET_UPDATED",
        entity="criteria_sets",
        entity_id=cs.id,
        before=before,
        after={"name": cs.name, "codes": sorted(i.code for i in body.items)},
        ip=client_ip(request),
    )
    await session.commit()
    return await _out(session, cs)
