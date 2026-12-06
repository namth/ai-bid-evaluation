"""/packages: gói thầu, nhà thầu, phân công, chuyển trạng thái (docs/07, BR-01, BR-18)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import ColumnElement

from app.core.deps import (
    AdminUser,
    CurrentUser,
    ScopedPackage,
    SessionDep,
    WritablePackage,
    client_ip,
    require_role,
)
from app.core.errors import AppError, ErrorCode
from app.models import Bidder, Package, PackageAssignment, PipelineStep, User
from app.models.enums import PackageStatus, StepStatus, UserRole
from app.schemas.packages import (
    AssignmentsIn,
    AssignmentsOut,
    BidderCreate,
    BidderOut,
    BidderUpdate,
    PackageCreate,
    PackageDetail,
    PackageList,
    PackageListItem,
    PackageOut,
    PackageUpdate,
    ReturnIn,
    StepList,
    StepOut,
    StepProgress,
)
from app.services import audit, pipeline
from app.services.criteria import clone_template
from app.services.state_machine import transition

router = APIRouter(prefix="/packages", tags=["packages"])

PAGE_SIZE = 20
_DUP_CODE = AppError(ErrorCode.DUPLICATE, details={"code": ["Mã gói thầu đã tồn tại"]})
_DUP_TAX = AppError(ErrorCode.DUPLICATE, details={"tax_code": ["Mã số thuế đã có trong gói thầu"]})

CreatorUser = Annotated[User, Depends(require_role(UserRole.ADMIN, UserRole.CHUYEN_VIEN))]


def _require_draft(package: Package) -> None:
    if package.status is not PackageStatus.DRAFT:
        raise AppError(
            ErrorCode.INVALID_STATE,
            "Chỉ sửa được khi gói thầu ở trạng thái Nháp",
            {"guard": "NOT_DRAFT", "status": package.status.value},
        )


def _package_snapshot(p: Package) -> dict[str, Any]:
    return {
        "code": p.code,
        "name": p.name,
        "closing_date": p.closing_date.isoformat() if p.closing_date else None,
    }


def _bidder_snapshot(b: Bidder) -> dict[str, Any]:
    return {"name": b.name, "tax_code": b.tax_code, "bid_price_vnd": b.bid_price_vnd}


async def _detail(session: SessionDep, package: Package) -> PackageDetail:
    bidders = (
        await session.scalars(
            select(Bidder).where(Bidder.package_id == package.id).order_by(Bidder.created_at)
        )
    ).all()
    assigned = (
        await session.scalars(
            select(PackageAssignment.user_id).where(PackageAssignment.package_id == package.id)
        )
    ).all()
    counts = dict(
        (
            await session.execute(
                select(PipelineStep.status, func.count())
                .where(PipelineStep.package_id == package.id)
                .group_by(PipelineStep.status)
            )
        )
        .tuples()
        .all()
    )
    progress = StepProgress(
        total=sum(counts.values()),
        pending=counts.get(StepStatus.PENDING, 0),
        running=counts.get(StepStatus.RUNNING, 0),
        done=counts.get(StepStatus.DONE, 0),
        loi=counts.get(StepStatus.LOI, 0),
    )
    base = PackageOut.model_validate(package).model_dump()
    return PackageDetail(
        **base,
        bidders=[BidderOut.model_validate(b) for b in bidders],
        assigned_user_ids=sorted(assigned),
        progress=progress,
    )


# ---- Gói thầu -----------------------------------------------------------------------------------


@router.get("", response_model=PackageList)
async def list_packages(
    user: CurrentUser,
    session: SessionDep,
    status_: Annotated[PackageStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
) -> PackageList:
    conds: list[ColumnElement[bool]] = []
    if user.role is UserRole.CHUYEN_VIEN:
        conds.append(
            Package.id.in_(select(PackageAssignment.package_id).where(PackageAssignment.user_id == user.id))
        )
    if status_ is not None:
        conds.append(Package.status == status_)
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conds.append(Package.code.ilike(like, escape="\\") | Package.name.ilike(like, escape="\\"))
    total = int(await session.scalar(select(func.count(Package.id)).where(*conds)) or 0)
    bidder_count = (
        select(func.count(Bidder.id))
        .where(Bidder.package_id == Package.id)
        .correlate(Package)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(Package, bidder_count)
            .where(*conds)
            .order_by(Package.created_at.desc(), Package.id)
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        )
    ).all()
    items = [PackageListItem(**PackageOut.model_validate(p).model_dump(), bidder_count=n) for p, n in rows]
    return PackageList(items=items, total=total, page=page, page_size=PAGE_SIZE)


@router.post("", response_model=PackageDetail, status_code=status.HTTP_201_CREATED)
async def create_package(
    body: PackageCreate, user: CreatorUser, session: SessionDep, request: Request
) -> PackageDetail:
    if await session.scalar(select(Package.id).where(Package.code == body.code)):
        raise _DUP_CODE
    package = Package(code=body.code, name=body.name, closing_date=body.closing_date, created_by=user.id)
    session.add(package)
    try:
        await session.flush()
    except IntegrityError as e:
        raise _DUP_CODE from e
    if body.template_set_id is not None:
        criteria_set = await clone_template(session, body.template_set_id, package.id)
        if criteria_set is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR, details={"template_set_id": ["Không tìm thấy bộ tiêu chí mẫu"]}
            )
        package.criteria_set_id = criteria_set.id
    if user.role is UserRole.CHUYEN_VIEN:  # người tạo tự được phân công (docs/02)
        session.add(PackageAssignment(package_id=package.id, user_id=user.id))
    await session.flush()
    await audit.record(
        session,
        actor_id=user.id,
        action="PACKAGE_CREATED",
        entity="packages",
        entity_id=package.id,
        after={**_package_snapshot(package), "template_set_id": str(body.template_set_id or "") or None},
        ip=client_ip(request),
    )
    await session.commit()
    await session.refresh(package)
    return await _detail(session, package)


@router.get("/{package_id}", response_model=PackageDetail)
async def get_package(package: ScopedPackage, session: SessionDep) -> PackageDetail:
    return await _detail(session, package)


@router.patch("/{package_id}", response_model=PackageDetail)
async def update_package(
    body: PackageUpdate, package: WritablePackage, user: CurrentUser, session: SessionDep, request: Request
) -> PackageDetail:
    _require_draft(package)
    sent = body.model_fields_set
    if ("code" in sent and body.code is None) or ("name" in sent and body.name is None):
        raise AppError(ErrorCode.VALIDATION_ERROR, details={"_": ["Mã và tên gói thầu không được để trống"]})
    before = _package_snapshot(package)
    if body.code is not None and body.code != package.code:
        if await session.scalar(select(Package.id).where(Package.code == body.code)):
            raise _DUP_CODE
        package.code = body.code
    if body.name is not None:
        package.name = body.name
    if "closing_date" in sent:
        package.closing_date = body.closing_date
    try:
        await session.flush()
    except IntegrityError as e:
        raise _DUP_CODE from e
    await audit.record(
        session,
        actor_id=user.id,
        action="PACKAGE_UPDATED",
        entity="packages",
        entity_id=package.id,
        before=before,
        after=_package_snapshot(package),
        ip=client_ip(request),
    )
    await session.commit()
    await session.refresh(package)
    return await _detail(session, package)


@router.put("/{package_id}/assignments", response_model=AssignmentsOut)
async def put_assignments(
    package_id: uuid.UUID, body: AssignmentsIn, admin: AdminUser, session: SessionDep, request: Request
) -> AssignmentsOut:
    package = await session.get(Package, package_id)
    if package is None:
        raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    wanted = set(body.user_ids)
    if wanted:
        valid = set(
            (
                await session.scalars(
                    select(User.id).where(
                        User.id.in_(wanted), User.role == UserRole.CHUYEN_VIEN, User.is_active.is_(True)
                    )
                )
            ).all()
        )
        if valid != wanted:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                details={"user_ids": ["Chỉ phân công được Chuyên viên đang hoạt động"]},
            )
    current = set(
        (
            await session.scalars(
                select(PackageAssignment.user_id).where(PackageAssignment.package_id == package_id)
            )
        ).all()
    )
    if current - wanted:
        await session.execute(
            delete(PackageAssignment).where(
                PackageAssignment.package_id == package_id, PackageAssignment.user_id.in_(current - wanted)
            )
        )
    for uid in wanted - current:
        session.add(PackageAssignment(package_id=package_id, user_id=uid))
    await session.flush()
    await audit.record(
        session,
        actor_id=admin.id,
        action="ASSIGNMENTS_UPDATED",
        entity="packages",
        entity_id=package_id,
        before={"user_ids": sorted(str(u) for u in current)},
        after={"user_ids": sorted(str(u) for u in wanted)},
        ip=client_ip(request),
    )
    await session.commit()
    return AssignmentsOut(user_ids=sorted(wanted))


# ---- Nhà thầu -----------------------------------------------------------------------------------


@router.post("/{package_id}/bidders", response_model=BidderOut, status_code=status.HTTP_201_CREATED)
async def create_bidder(
    body: BidderCreate, package: WritablePackage, user: CurrentUser, session: SessionDep, request: Request
) -> Bidder:
    _require_draft(package)
    bidder = Bidder(
        package_id=package.id, name=body.name, tax_code=body.tax_code, bid_price_vnd=body.bid_price_vnd
    )
    session.add(bidder)
    try:
        await session.flush()
    except IntegrityError as e:
        raise _DUP_TAX from e
    await audit.record(
        session,
        actor_id=user.id,
        action="BIDDER_CREATED",
        entity="bidders",
        entity_id=bidder.id,
        after=_bidder_snapshot(bidder),
        ip=client_ip(request),
    )
    await session.commit()
    await session.refresh(bidder)
    return bidder


async def _get_bidder(session: SessionDep, package: Package, bidder_id: uuid.UUID) -> Bidder:
    bidder = await session.scalar(
        select(Bidder).where(Bidder.id == bidder_id, Bidder.package_id == package.id).with_for_update()
    )
    if bidder is None:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy nhà thầu")
    return bidder


@router.patch("/{package_id}/bidders/{bidder_id}", response_model=BidderOut)
async def update_bidder(
    bidder_id: uuid.UUID,
    body: BidderUpdate,
    package: WritablePackage,
    user: CurrentUser,
    session: SessionDep,
    request: Request,
) -> Bidder:
    _require_draft(package)
    bidder = await _get_bidder(session, package, bidder_id)
    sent = body.model_fields_set
    if "name" in sent and body.name is None:
        raise AppError(ErrorCode.VALIDATION_ERROR, details={"name": ["Tên nhà thầu không được để trống"]})
    before = _bidder_snapshot(bidder)
    if "name" in sent and body.name is not None:
        bidder.name = body.name
    if "tax_code" in sent:
        bidder.tax_code = body.tax_code
    if "bid_price_vnd" in sent:
        bidder.bid_price_vnd = body.bid_price_vnd
    try:
        await session.flush()
    except IntegrityError as e:
        raise _DUP_TAX from e
    await audit.record(
        session,
        actor_id=user.id,
        action="BIDDER_UPDATED",
        entity="bidders",
        entity_id=bidder.id,
        before=before,
        after=_bidder_snapshot(bidder),
        ip=client_ip(request),
    )
    await session.commit()
    await session.refresh(bidder)
    return bidder


@router.delete("/{package_id}/bidders/{bidder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bidder(
    bidder_id: uuid.UUID, package: WritablePackage, user: CurrentUser, session: SessionDep, request: Request
) -> Response:
    _require_draft(package)
    bidder = await _get_bidder(session, package, bidder_id)
    before = _bidder_snapshot(bidder)
    await session.delete(bidder)
    await session.flush()
    await audit.record(
        session,
        actor_id=user.id,
        action="BIDDER_DELETED",
        entity="bidders",
        entity_id=bidder_id,
        before=before,
        ip=client_ip(request),
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Chuyển trạng thái (BR-01) -------------------------------------------------------------------


async def _move(
    session: SessionDep,
    package: Package,
    to: PackageStatus,
    user: User,
    request: Request,
    reason: str | None = None,
) -> PackageDetail:
    moved = await transition(session, package.id, to, actor=user, ip=client_ip(request), reason=reason)
    await session.commit()
    await session.refresh(moved)
    return await _detail(session, moved)


@router.post("/{package_id}/start", response_model=PackageDetail)
async def start_package(
    package: WritablePackage, user: CurrentUser, session: SessionDep, request: Request
) -> PackageDetail:
    return await _move(session, package, PackageStatus.PROCESSING, user, request)


@router.post("/{package_id}/submit", response_model=PackageDetail)
async def submit_package(
    package: ScopedPackage, user: CurrentUser, session: SessionDep, request: Request
) -> PackageDetail:
    return await _move(session, package, PackageStatus.LEADER_REVIEW, user, request)


@router.post("/{package_id}/approve", response_model=PackageDetail)
async def approve_package(
    package: ScopedPackage, user: CurrentUser, session: SessionDep, request: Request
) -> PackageDetail:
    return await _move(session, package, PackageStatus.COMPLETED, user, request)


@router.post("/{package_id}/return", response_model=PackageDetail)
async def return_package(
    body: ReturnIn, package: ScopedPackage, user: CurrentUser, session: SessionDep, request: Request
) -> PackageDetail:
    return await _move(session, package, PackageStatus.EXPERT_REVIEW, user, request, reason=body.reason)


# ---- Bước pipeline ------------------------------------------------------------------------------


@router.get("/{package_id}/steps", response_model=StepList)
async def list_steps(package: ScopedPackage, session: SessionDep) -> StepList:
    rows = await session.scalars(
        select(PipelineStep)
        .where(PipelineStep.package_id == package.id)
        .order_by(PipelineStep.created_at, PipelineStep.step_key, PipelineStep.id)
    )
    return StepList(items=[StepOut.model_validate(r) for r in rows.all()])


@router.post("/{package_id}/steps/{step_id}/retry", response_model=StepOut)
async def retry_step(
    package: WritablePackage, step_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> PipelineStep:
    step = await pipeline.retry_step(session, package.id, step_id, actor=user, ip=client_ip(request))
    await session.commit()
    return step
