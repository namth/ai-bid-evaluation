"""TASK-005: phạm vi dữ liệu (BR-18, INV-8, TC-08) và phân công."""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.models import AuditLog
from app.models.enums import UserRole
from tests.integration.conftest import SeedUser, UserFactory, login_as
from tests.integration.helpers import PACKAGES, add_bidder, create_package


@pytest.fixture
async def world(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> dict[str, SeedUser | str]:
    """Gói của CV `owner`; CV `outsider` không được phân công; LĐ và Admin xem tất cả."""
    owner, outsider = await make_user(UserRole.CHUYEN_VIEN), await make_user(UserRole.CHUYEN_VIEN)
    leader, admin = await make_user(UserRole.LANH_DAO), await make_user(UserRole.ADMIN)
    await login_as(client, owner)
    pkg = await create_package(client)
    bidder = await add_bidder(client, pkg["id"])
    return {
        "owner": owner,
        "outsider": outsider,
        "leader": leader,
        "admin": admin,
        "pid": str(pkg["id"]),
        "bid": str(bidder["id"]),
    }


async def test_cv_ngoai_phan_cong_nhan_404_o_moi_diem(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str]
) -> None:
    pid, bid = str(world["pid"]), str(world["bid"])
    await login_as(client, world["outsider"])  # type: ignore[arg-type]
    calls = [
        ("GET", f"{PACKAGES}/{pid}", None),
        ("PATCH", f"{PACKAGES}/{pid}", {"name": "Chiếm gói"}),
        ("POST", f"{PACKAGES}/{pid}/bidders", {"name": "NT"}),
        ("PATCH", f"{PACKAGES}/{pid}/bidders/{bid}", {"name": "NT"}),
        ("DELETE", f"{PACKAGES}/{pid}/bidders/{bid}", None),
        ("POST", f"{PACKAGES}/{pid}/start", None),
        ("POST", f"{PACKAGES}/{pid}/submit", None),
    ]
    for method, url, body in calls:
        r = await client.request(method, url, json=body)
        assert r.status_code == 404, (method, url)
        assert r.json()["error"]["code"] == "PACKAGE_NOT_FOUND"
    # Không phân biệt được với gói không tồn tại
    r2 = await client.get(f"{PACKAGES}/{uuid.uuid4()}")
    assert (r2.status_code, r2.json()["error"]["code"]) == (404, "PACKAGE_NOT_FOUND")
    assert (await client.get(f"{PACKAGES}/khong-phai-uuid")).status_code == 400
    # Danh sách không chứa gói ngoài phạm vi
    listing = (await client.get(PACKAGES)).json()
    assert pid not in [p["id"] for p in listing["items"]]


async def test_lanh_dao_chi_xem(client: httpx.AsyncClient, world: dict[str, SeedUser | str]) -> None:
    pid, bid = str(world["pid"]), str(world["bid"])
    await login_as(client, world["leader"])  # type: ignore[arg-type]
    assert (await client.get(f"{PACKAGES}/{pid}")).status_code == 200
    assert pid in [p["id"] for p in (await client.get(PACKAGES)).json()["items"]]
    for method, url, body in (
        ("PATCH", f"{PACKAGES}/{pid}", {"name": "x"}),
        ("POST", f"{PACKAGES}/{pid}/bidders", {"name": "NT"}),
        ("DELETE", f"{PACKAGES}/{pid}/bidders/{bid}", None),
        ("POST", f"{PACKAGES}/{pid}/start", None),
        ("POST", PACKAGES, {"code": "GT-LD", "name": "Gói của lãnh đạo"}),
    ):
        r = await client.request(method, url, json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "FORBIDDEN"), (method, url)


async def test_admin_va_cv_duoc_phan_cong_thay_goi(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str]
) -> None:
    pid = str(world["pid"])
    for who in ("admin", "owner"):
        await login_as(client, world[who])  # type: ignore[arg-type]
        r = await client.get(f"{PACKAGES}/{pid}")
        assert r.status_code == 200, who
        assert str(world["owner"].id) in r.json()["assigned_user_ids"]  # type: ignore[union-attr]


async def test_phan_cong_chi_admin_va_co_hieu_luc_ngay(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], api_app: FastAPI
) -> None:
    pid = str(world["pid"])
    outsider, owner, leader = world["outsider"], world["owner"], world["leader"]
    assert isinstance(outsider, SeedUser) and isinstance(owner, SeedUser) and isinstance(leader, SeedUser)

    await login_as(client, owner)
    r = await client.put(f"{PACKAGES}/{pid}/assignments", json={"user_ids": [str(owner.id)]})
    assert r.status_code == 403  # kể cả CV được phân công

    await login_as(client, world["admin"])  # type: ignore[arg-type]
    r = await client.put(f"{PACKAGES}/{pid}/assignments", json={"user_ids": [str(outsider.id)]})
    assert r.status_code == 200 and r.json() == {"user_ids": [str(outsider.id)]}

    await login_as(client, outsider)
    assert (await client.get(f"{PACKAGES}/{pid}")).status_code == 200
    await login_as(client, owner)  # bị gỡ phân công → mất quyền ngay
    assert (await client.get(f"{PACKAGES}/{pid}")).status_code == 404

    async with api_app.state.db.sessionmaker() as s:
        log = (
            await s.scalars(
                select(AuditLog)
                .where(AuditLog.action == "ASSIGNMENTS_UPDATED", AuditLog.entity_id == uuid.UUID(pid))
                .order_by(AuditLog.id.desc())
            )
        ).first()
    assert log is not None and log.after == {"user_ids": [str(outsider.id)]}
    assert log.before == {"user_ids": [str(owner.id)]}


async def test_phan_cong_chi_nhan_chuyen_vien_dang_hoat_dong(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], make_user: UserFactory
) -> None:
    pid = str(world["pid"])
    locked = await make_user(is_active=False)
    await login_as(client, world["admin"])  # type: ignore[arg-type]
    leader = world["leader"]
    assert isinstance(leader, SeedUser)
    for bad in (str(leader.id), str(locked.id), str(uuid.uuid4())):
        r = await client.put(f"{PACKAGES}/{pid}/assignments", json={"user_ids": [bad]})
        assert r.status_code == 400, bad
        assert "user_ids" in r.json()["error"]["details"]
    r = await client.put(f"{PACKAGES}/{uuid.uuid4()}/assignments", json={"user_ids": []})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "PACKAGE_NOT_FOUND")
    # Danh sách rỗng hợp lệ: gỡ hết
    r = await client.put(f"{PACKAGES}/{pid}/assignments", json={"user_ids": []})
    assert r.status_code == 200 and r.json() == {"user_ids": []}
