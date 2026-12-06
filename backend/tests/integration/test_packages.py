"""TASK-005: CRUD gói thầu và nhà thầu (docs/07), nhân bản bộ tiêu chí mẫu."""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.models import AuditLog, CriteriaSet, Criterion
from app.models.enums import UserRole
from tests.integration.conftest import SeedUser, UserFactory, login_as
from tests.integration.helpers import PACKAGES, add_bidder, create_package, package_body, seed_template


@pytest.fixture
async def cv(client: httpx.AsyncClient, make_user: UserFactory) -> SeedUser:
    user = await make_user(UserRole.CHUYEN_VIEN)
    await login_as(client, user)
    return user


async def test_chua_dang_nhap_401(client: httpx.AsyncClient) -> None:
    assert (await client.get(PACKAGES)).status_code == 401


async def test_tao_goi_cv_tu_duoc_phan_cong_va_nhan_ban_bo_tieu_chi(
    client: httpx.AsyncClient, cv: SeedUser, api_app: FastAPI
) -> None:
    template_id = await seed_template(api_app)
    r = await client.post(
        PACKAGES,
        json=package_body(code="  GT-NB-1  ", closing_date="2026-12-31", template_set_id=str(template_id)),
    )
    assert r.status_code == 201, r.text
    pkg = r.json()
    assert pkg["code"] == "GT-NB-1" and pkg["status"] == "DRAFT" and pkg["closing_date"] == "2026-12-31"
    assert pkg["assigned_user_ids"] == [str(cv.id)]
    assert pkg["progress"] == {"total": 0, "pending": 0, "running": 0, "done": 0, "loi": 0}

    async with api_app.state.db.sessionmaker() as s:
        new_set = await s.get(CriteriaSet, uuid.UUID(pkg["criteria_set_id"]))
        assert new_set is not None
        assert (new_set.is_template, new_set.source_set_id, str(new_set.package_id)) == (
            False,
            template_id,
            pkg["id"],
        )
        copies = {
            c.code: c
            for c in (await s.scalars(select(Criterion).where(Criterion.set_id == new_set.id))).all()
        }
        originals = {
            c.code: c
            for c in (await s.scalars(select(Criterion).where(Criterion.set_id == template_id))).all()
        }
        assert set(copies) == set(originals) == {"1", "1.1", "1.2"}
        assert copies["1.1"].parent_id == copies["1"].id  # cây cha–con trỏ vào bản sao, không phải bản gốc
        assert copies["1.1"].id != originals["1.1"].id and copies["1.2"].params == {"fields": []}
        assert copies["1.2"].requirement == "Yêu cầu"
    # Sửa bản sao không đụng bộ mẫu: bộ mẫu vẫn còn nguyên
    assert len(originals) == 3


async def test_tao_goi_template_khong_hop_le_400(
    client: httpx.AsyncClient, cv: SeedUser, api_app: FastAPI
) -> None:
    pkg = await create_package(client, template_set_id=str(await seed_template(api_app)))
    for bad in (str(uuid.uuid4()), str(pkg["criteria_set_id"])):  # không tồn tại / không phải bộ mẫu
        r = await client.post(PACKAGES, json=package_body(template_set_id=bad))
        assert r.status_code == 400
        assert r.json()["error"]["details"]["template_set_id"] == ["Không tìm thấy bộ tiêu chí mẫu"]


async def test_tao_goi_ghi_audit_va_loi_khong_de_lai_goi(
    client: httpx.AsyncClient, cv: SeedUser, api_app: FastAPI
) -> None:
    code = f"GT-{uuid.uuid4().hex[:8]}"
    r = await client.post(PACKAGES, json=package_body(code=code, template_set_id=str(uuid.uuid4())))
    assert r.status_code == 400
    # Giao dịch bị huỷ: mã chưa bị chiếm
    assert (await client.post(PACKAGES, json=package_body(code=code))).status_code == 201
    pid = uuid.UUID((await client.get(PACKAGES, params={"q": code})).json()["items"][0]["id"])
    async with api_app.state.db.sessionmaker() as s:
        [log] = (await s.scalars(select(AuditLog).where(AuditLog.entity_id == pid))).all()
    assert (log.action, log.actor_id) == ("PACKAGE_CREATED", cv.id)


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"code": "   "}, "code"),
        ({"name": ""}, "name"),
        ({"code": "x" * 51}, "code"),
        ({"closing_date": "31/12/2026"}, "closing_date"),
        ({"status": "COMPLETED"}, "status"),
    ],
)
async def test_tao_goi_du_lieu_sai_400(
    client: httpx.AsyncClient, cv: SeedUser, overrides: dict[str, object], field: str
) -> None:
    r = await client.post(PACKAGES, json=package_body(**overrides))
    assert r.status_code == 400
    assert field in r.json()["error"]["details"]


async def test_trung_ma_goi_409(client: httpx.AsyncClient, cv: SeedUser) -> None:
    pkg = await create_package(client)
    r = await client.post(PACKAGES, json=package_body(code=pkg["code"]))
    assert r.status_code == 409
    assert r.json()["error"]["details"] == {"code": ["Mã gói thầu đã tồn tại"]}
    other = await create_package(client)
    r = await client.patch(f"{PACKAGES}/{other['id']}", json={"code": pkg["code"]})
    assert r.status_code == 409


async def test_sua_goi_chi_khi_nhap(client: httpx.AsyncClient, cv: SeedUser) -> None:
    pkg = await create_package(client, closing_date="2026-12-31")
    url = f"{PACKAGES}/{pkg['id']}"
    r = await client.patch(url, json={"name": "  Tên mới  "})
    assert r.status_code == 200 and r.json()["name"] == "Tên mới" and r.json()["closing_date"] == "2026-12-31"
    r = await client.patch(url, json={"closing_date": None})  # null tường minh = xoá ngày
    assert r.json()["closing_date"] is None
    assert (await client.patch(url, json={"name": None})).status_code == 400
    assert (await client.patch(url, json={"status": "COMPLETED"})).status_code == 400


async def test_danh_sach_loc_tim_kiem_phan_trang(
    client: httpx.AsyncClient, cv: SeedUser, make_user: UserFactory, api_app: FastAPI
) -> None:
    tag = uuid.uuid4().hex[:8]
    for i in range(3):
        await create_package(client, code=f"LS-{tag}-{i}", name=f"Mua sắm {tag}_{i}")
    await create_package(client, code=f"LS-{tag}-X", name=f"Khác 100% {tag}")

    items = (await client.get(PACKAGES, params={"q": tag})).json()
    assert items["total"] == 4 and items["page"] == 1 and items["page_size"] == 20
    assert all(i["bidder_count"] == 0 for i in items["items"])
    assert (await client.get(PACKAGES, params={"q": f"{tag}_1"})).json()["total"] == 1
    assert (await client.get(PACKAGES, params={"q": "100%"})).json()["total"] >= 1
    assert (await client.get(PACKAGES, params={"q": "%"})).json()[
        "total"
    ] == 1  # % là ký tự thường, không phải wildcard
    assert (await client.get(PACKAGES, params={"q": tag, "status": "COMPLETED"})).json()["total"] == 0
    assert (await client.get(PACKAGES, params={"status": "SAI"})).status_code == 400
    assert (await client.get(PACKAGES, params={"page": 0})).status_code == 400
    assert (await client.get(PACKAGES, params={"q": tag, "page": 2})).json()["items"] == []

    # Đếm nhà thầu
    first = items["items"][0]
    await add_bidder(client, first["id"])
    await add_bidder(client, first["id"])
    again = (await client.get(PACKAGES, params={"q": first["code"]})).json()["items"][0]
    assert again["bidder_count"] == 2


async def test_nha_thau_crud_va_audit(client: httpx.AsyncClient, cv: SeedUser, api_app: FastAPI) -> None:
    pkg = await create_package(client)
    url = f"{PACKAGES}/{pkg['id']}/bidders"
    r = await client.post(
        url, json={"name": "  Công ty A  ", "tax_code": "0101234567", "bid_price_vnd": 432300000}
    )
    assert r.status_code == 201
    bidder = r.json()
    assert bidder["name"] == "Công ty A" and bidder["bid_price_vnd"] == "432300000"  # tiền là chuỗi (docs/07)

    r = await client.patch(f"{url}/{bidder['id']}", json={"bid_price_vnd": "500000000", "tax_code": None})
    assert r.status_code == 200
    assert (r.json()["bid_price_vnd"], r.json()["tax_code"]) == ("500000000", None)
    assert (await client.get(f"{PACKAGES}/{pkg['id']}")).json()["bidders"][0]["name"] == "Công ty A"

    assert (await client.delete(f"{url}/{bidder['id']}")).status_code == 204
    assert (await client.delete(f"{url}/{bidder['id']}")).status_code == 404
    assert (await client.get(f"{PACKAGES}/{pkg['id']}")).json()["bidders"] == []

    async with api_app.state.db.sessionmaker() as s:
        actions = (
            await s.scalars(select(AuditLog.action).where(AuditLog.entity == "bidders").order_by(AuditLog.id))
        ).all()
    assert list(actions)[-3:] == ["BIDDER_CREATED", "BIDDER_UPDATED", "BIDDER_DELETED"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "NT", "tax_code": "12345"}, "tax_code"),
        ({"name": "NT", "bid_price_vnd": 1.5}, "bid_price_vnd"),
        ({"name": "NT", "bid_price_vnd": -1}, "bid_price_vnd"),
        ({"name": "NT", "bid_price_vnd": True}, "bid_price_vnd"),
        ({"name": "NT", "bid_price_vnd": "1,5 tỷ"}, "bid_price_vnd"),
    ],
)
async def test_nha_thau_du_lieu_sai_400(
    client: httpx.AsyncClient, cv: SeedUser, body: dict[str, object], field: str
) -> None:
    pkg = await create_package(client)
    r = await client.post(f"{PACKAGES}/{pkg['id']}/bidders", json=body)
    assert r.status_code == 400
    assert field in r.json()["error"]["details"]


async def test_nha_thau_trung_mst_trong_goi_409_nhung_khac_goi_duoc(
    client: httpx.AsyncClient, cv: SeedUser
) -> None:
    a, b = await create_package(client), await create_package(client)
    await add_bidder(client, a["id"], tax_code="0101234567")
    r = await client.post(f"{PACKAGES}/{a['id']}/bidders", json={"name": "NT2", "tax_code": "0101234567"})
    assert r.status_code == 409 and r.json()["error"]["details"] == {
        "tax_code": ["Mã số thuế đã có trong gói thầu"]
    }
    await add_bidder(client, b["id"], tax_code="0101234567")
    # Nhà thầu không MST không bị coi là trùng
    await add_bidder(client, a["id"])
    await add_bidder(client, a["id"])


async def test_nha_thau_thuoc_goi_khac_404(client: httpx.AsyncClient, cv: SeedUser) -> None:
    a, b = await create_package(client), await create_package(client)
    bidder = await add_bidder(client, a["id"])
    r = await client.patch(f"{PACKAGES}/{b['id']}/bidders/{bidder['id']}", json={"name": "Đổi"})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")


async def test_nha_thau_chi_sua_khi_nhap(client: httpx.AsyncClient, cv: SeedUser, api_app: FastAPI) -> None:
    from sqlalchemy import update

    from app.models import Package
    from app.models.enums import PackageStatus

    pkg = await create_package(client)
    bidder = await add_bidder(client, pkg["id"])
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(Package).where(Package.id == uuid.UUID(pkg["id"])).values(status=PackageStatus.PROCESSING)
        )
        await s.commit()
    for method, url, body in (
        ("POST", f"{PACKAGES}/{pkg['id']}/bidders", {"name": "NT"}),
        ("PATCH", f"{PACKAGES}/{pkg['id']}/bidders/{bidder['id']}", {"name": "Đổi"}),
        ("DELETE", f"{PACKAGES}/{pkg['id']}/bidders/{bidder['id']}", None),
        ("PATCH", f"{PACKAGES}/{pkg['id']}", {"name": "Đổi"}),
    ):
        r = await client.request(method, url, json=body)
        assert r.status_code == 409, (method, url)
        assert r.json()["error"]["details"]["guard"] == "NOT_DRAFT"
