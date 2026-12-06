"""TASK-005: máy trạng thái BR-01 — TC-07 (cặp hợp lệ/không hợp lệ + audit), TC-48 (guard HSMT…)."""

from __future__ import annotations

import itertools
import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from app.core.errors import AppError, ErrorCode
from app.models import AuditLog, CriteriaSet, Criterion, Evaluation, Package, PipelineStep, User
from app.models.enums import (
    DocumentKind,
    ExpertResult,
    PackageStatus,
    StepStatus,
    StepType,
    UserRole,
)
from app.services.state_machine import TRANSITIONS, transition
from tests.integration.conftest import SeedUser, UserFactory, login_as
from tests.integration.helpers import (
    PACKAGES,
    add_bidder,
    add_document,
    add_evaluation,
    create_package,
    seed_template,
)

S = PackageStatus


@pytest.fixture
async def admin(client: httpx.AsyncClient, make_user: UserFactory) -> SeedUser:
    user = await make_user(UserRole.ADMIN)
    await login_as(client, user)
    return user


async def _ready_package(client: httpx.AsyncClient, app: FastAPI) -> tuple[str, str, dict[str, object]]:
    """Gói DRAFT đủ điều kiện start: bộ tiêu chí, HSMT, 1 nhà thầu có E-HSDT."""
    pkg = await create_package(client, template_set_id=str(await seed_template(app)))
    pid = uuid.UUID(str(pkg["id"]))
    bidder = await add_bidder(client, pid)
    await add_document(app, pid, DocumentKind.HSMT)
    await add_document(app, pid, DocumentKind.EHSDT, uuid.UUID(str(bidder["id"])))
    return str(pid), str(bidder["id"]), pkg


async def _statuses(app: FastAPI, pid: str) -> list[StepStatus]:
    async with app.state.db.sessionmaker() as s:
        rows = await s.scalars(select(PipelineStep.status).where(PipelineStep.package_id == uuid.UUID(pid)))
        return list(rows.all())


async def _audit_actions(
    app: FastAPI, pid: str
) -> list[tuple[str, dict[str, object] | None, dict[str, object] | None]]:
    async with app.state.db.sessionmaker() as s:
        rows = await s.scalars(
            select(AuditLog)
            .where(AuditLog.entity == "packages", AuditLog.entity_id == uuid.UUID(pid))
            .order_by(AuditLog.id)
        )
        return [(r.action, r.before, r.after) for r in rows.all()]


# ---- TC-48: guard khi bắt đầu xử lý ---------------------------------------------------------------


async def test_start_thieu_hsmt_409(client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI) -> None:
    pkg = await create_package(client, template_set_id=str(await seed_template(api_app)))
    bidder = await add_bidder(client, pkg["id"])
    await add_document(api_app, uuid.UUID(str(pkg["id"])), DocumentKind.EHSDT, uuid.UUID(str(bidder["id"])))
    r = await client.post(f"{PACKAGES}/{pkg['id']}/start")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE"
    assert r.json()["error"]["details"]["guard"] == "HSMT_REQUIRED"
    assert (await client.get(f"{PACKAGES}/{pkg['id']}")).json()["status"] == "DRAFT"


async def test_start_thieu_nha_thau_hoac_ehsdt_hoac_tieu_chi(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    pkg = await create_package(client)
    pid = uuid.UUID(str(pkg["id"]))
    await add_document(api_app, pid, DocumentKind.HSMT)

    r = await client.post(f"{PACKAGES}/{pid}/start")
    assert r.json()["error"]["details"]["guard"] == "BIDDER_REQUIRED"

    bidder = await add_bidder(client, pid)
    r = await client.post(f"{PACKAGES}/{pid}/start")
    err = r.json()["error"]["details"]
    assert err["guard"] == "BIDDER_WITHOUT_EHSDT" and err["bidder_ids"] == [bidder["id"]]

    await add_document(api_app, pid, DocumentKind.EHSDT, uuid.UUID(str(bidder["id"])))
    r = await client.post(f"{PACKAGES}/{pid}/start")  # chưa có bộ tiêu chí
    assert r.json()["error"]["details"]["guard"] == "CRITERIA_REQUIRED"


async def test_start_bo_tieu_chi_chi_co_nhom_khong_du(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    pid, _, pkg = await _ready_package(client, api_app)
    async with api_app.state.db.sessionmaker() as s:
        set_id = uuid.UUID(str(pkg["criteria_set_id"]))
        await s.execute(
            update(Criterion)
            .where(Criterion.set_id == set_id, Criterion.kind != "GROUP")
            .values(kind="GROUP")
        )
        await s.commit()
    r = await client.post(f"{PACKAGES}/{pid}/start")
    assert r.json()["error"]["details"]["guard"] == "CRITERIA_REQUIRED"


# ---- TC-07: luồng đầy đủ + audit ------------------------------------------------------------------


async def test_luong_day_du_voi_audit(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    cv = await make_user(UserRole.CHUYEN_VIEN)
    leader = await make_user(UserRole.LANH_DAO)
    await login_as(client, cv)
    pid, bidder_id, pkg = await _ready_package(client, api_app)

    # DRAFT → PROCESSING: khoá bộ tiêu chí + 2 bước CONVERT (HSMT, E-HSDT)
    r = await client.post(f"{PACKAGES}/{pid}/start")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PROCESSING"
    assert r.json()["progress"]["pending"] == 2
    async with api_app.state.db.sessionmaker() as s:
        crit_set = await s.get(CriteriaSet, uuid.UUID(str(pkg["criteria_set_id"])))
        assert crit_set is not None and crit_set.locked_at is not None
        steps = (await s.scalars(select(PipelineStep).where(PipelineStep.package_id == uuid.UUID(pid)))).all()
        assert {st.step_type for st in steps} == {StepType.CONVERT}
    assert (await client.post(f"{PACKAGES}/{pid}/start")).status_code == 409  # không start hai lần

    # PROCESSING → EXPERT_REVIEW: chỉ hệ thống, và chỉ khi mọi bước DONE/LOI (BR-08)
    async with api_app.state.db.sessionmaker() as s:
        with pytest.raises(AppError) as exc:
            await transition(s, uuid.UUID(pid), S.EXPERT_REVIEW, actor=None)
        assert exc.value.details["guard"] == "STEPS_NOT_FINISHED"
        await s.rollback()
        user = await s.get(User, cv.id)
        with pytest.raises(AppError) as exc2:  # người dùng không được tự chuyển bước hệ thống
            await transition(s, uuid.UUID(pid), S.EXPERT_REVIEW, actor=user)
        assert exc2.value.code is ErrorCode.FORBIDDEN
        await s.rollback()
        await s.execute(
            update(PipelineStep)
            .where(PipelineStep.package_id == uuid.UUID(pid))
            .values(status=StepStatus.DONE)
        )
        await transition(s, uuid.UUID(pid), S.EXPERT_REVIEW, actor=None)
        await s.commit()

    # EXPERT_REVIEW → LEADER_REVIEW: cần KQ chuyên gia mọi tiêu chí (BR-16)
    async with api_app.state.db.sessionmaker() as s:
        crit_id = (
            await s.scalars(
                select(Criterion.id)
                .where(Criterion.set_id == uuid.UUID(str(pkg["criteria_set_id"])))
                .limit(1)
            )
        ).one()
    ev = await add_evaluation(api_app, uuid.UUID(bidder_id), crit_id)
    r = await client.post(f"{PACKAGES}/{pid}/submit")
    assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_INCOMPLETE"
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(update(Evaluation).where(Evaluation.id == ev).values(expert_result=ExpertResult.DAT))
        await s.commit()
    r = await client.post(f"{PACKAGES}/{pid}/submit")
    assert r.status_code == 200 and r.json()["status"] == "LEADER_REVIEW"

    # Lãnh đạo: trả lại (lý do ≥ 10 ký tự) rồi duyệt
    await login_as(client, leader)
    r = await client.post(f"{PACKAGES}/{pid}/return", json={"reason": "ngắn"})
    assert r.status_code == 400 and "reason" in r.json()["error"]["details"]
    r = await client.post(f"{PACKAGES}/{pid}/return", json={"reason": "  Cần làm rõ thêm tiêu chí 1.2  "})
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["return_reason"]) == (
        "EXPERT_REVIEW",
        "Cần làm rõ thêm tiêu chí 1.2",
    )
    await login_as(client, cv)
    assert (await client.post(f"{PACKAGES}/{pid}/submit")).status_code == 200
    assert (await client.post(f"{PACKAGES}/{pid}/approve")).status_code == 403  # CV không duyệt
    await login_as(client, leader)
    r = await client.post(f"{PACKAGES}/{pid}/approve")
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED" and r.json()["completed_at"]

    # COMPLETED: không chuyển tiếp, không sửa (BR-02)
    for path, body in (("approve", None), ("return", {"reason": "đã hoàn tất rồi mà"}), ("submit", None)):
        r = await client.post(f"{PACKAGES}/{pid}/{path}", json=body)
        assert r.status_code == 409, path
    await login_as(client, cv)
    assert (await client.patch(f"{PACKAGES}/{pid}", json={"name": "Đổi tên"})).status_code == 409

    # Mỗi chuyển trạng thái có đúng một audit, before/after khớp
    trail = [
        (a, (b or {}).get("status"), (af or {}).get("status"))
        for a, b, af in await _audit_actions(api_app, pid)
    ]
    assert [t for t in trail if t[0] == "PACKAGE_STATUS_CHANGED"] == [
        ("PACKAGE_STATUS_CHANGED", "DRAFT", "PROCESSING"),
        ("PACKAGE_STATUS_CHANGED", "PROCESSING", "EXPERT_REVIEW"),
        ("PACKAGE_STATUS_CHANGED", "EXPERT_REVIEW", "LEADER_REVIEW"),
        ("PACKAGE_STATUS_CHANGED", "LEADER_REVIEW", "EXPERT_REVIEW"),
        ("PACKAGE_STATUS_CHANGED", "EXPERT_REVIEW", "LEADER_REVIEW"),
        ("PACKAGE_STATUS_CHANGED", "LEADER_REVIEW", "COMPLETED"),
    ]


@pytest.mark.parametrize(
    ("frm", "to"),
    [p for p in itertools.product(S, S) if p not in TRANSITIONS],
    ids=lambda s: s.value,
)
async def test_moi_cap_khong_hop_le_409(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI, frm: PackageStatus, to: PackageStatus
) -> None:
    pkg = await create_package(client)
    pid = uuid.UUID(str(pkg["id"]))
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(update(Package).where(Package.id == pid).values(status=frm))
        await s.commit()
        with pytest.raises(AppError) as exc:
            await transition(s, pid, to, actor=await s.get(User, admin.id))
        assert exc.value.code is ErrorCode.INVALID_STATE
        assert exc.value.details["guard"] == "TRANSITION_NOT_ALLOWED"
        await s.rollback()
        assert (await s.get(Package, pid)).status is frm  # type: ignore[union-attr]
    # Chuyển thất bại không để lại audit trạng thái
    assert [a for a, _, _ in await _audit_actions(api_app, str(pid))] == ["PACKAGE_CREATED"]


async def test_chuyen_hop_le_dung_vai_tro() -> None:
    """Bảng BR-01: vai trò của từng cặp hợp lệ."""
    assert TRANSITIONS[(S.PROCESSING, S.EXPERT_REVIEW)].roles == frozenset()  # hệ thống
    assert TRANSITIONS[(S.DRAFT, S.PROCESSING)].roles == {UserRole.ADMIN, UserRole.CHUYEN_VIEN}
    assert TRANSITIONS[(S.EXPERT_REVIEW, S.LEADER_REVIEW)].roles == {UserRole.CHUYEN_VIEN}
    assert TRANSITIONS[(S.LEADER_REVIEW, S.COMPLETED)].roles == {UserRole.LANH_DAO}
    assert TRANSITIONS[(S.LEADER_REVIEW, S.EXPERT_REVIEW)].roles == {UserRole.LANH_DAO}
    assert len(TRANSITIONS) == 5
