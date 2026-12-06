"""TASK-012: bộ tiêu chí — TC-29 (BR-15 nhân bản/khoá), BR-21 (params, công thức), seed."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select, update

from app.models import AuditLog, CriteriaSet, Criterion, Package
from app.models.enums import PackageStatus, UserRole
from app.scripts.seed_criteria import ITEMS, TEMPLATE_NAME, seed
from tests.integration.conftest import SeedUser, UserFactory, api_settings, login_as
from tests.integration.helpers import PACKAGES, create_package, seed_template

SETS = "/api/v1/criteria-sets"


def item(code: str, **kw: Any) -> dict[str, Any]:
    return {"form": "MAU_01", "code": code, "title": f"Tiêu chí {code}", "kind": "QUALITATIVE", **kw}


FORMULA_ITEM = item(
    "1.2",
    kind="QUANTITATIVE",
    parent_code="1",
    requirement="Doanh thu bình quân 3 năm gần nhất ≥ 8.000.000.000 VND",
    params={
        "fields": [
            {"key": f"dt_{y}", "label": f"Doanh thu {y}", "type": "money"} for y in (2023, 2024, 2025)
        ],
        "formula": "round_vnd(avg([dt_2023, dt_2024, dt_2025])) >= 8000000000",
    },
)


def tree(*extra: dict[str, Any]) -> list[dict[str, Any]]:
    return [item("1", kind="GROUP"), item("1.1", parent_code="1"), *extra]


@pytest.fixture
async def admin(client: httpx.AsyncClient, make_user: UserFactory) -> SeedUser:
    user = await make_user(UserRole.ADMIN)
    await login_as(client, user)
    return user


async def _new_template(
    client: httpx.AsyncClient, items: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    r = await client.post(SETS, json={"name": f"Mẫu {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    if items is not None:
        r = await client.put(f"{SETS}/{body['id']}", json={"items": items})
        assert r.status_code == 200, r.text
        body = r.json()
    return body


# ---- Phân quyền ---------------------------------------------------------------------------------


async def test_phan_quyen_bo_mau(client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI) -> None:
    tmpl = await seed_template(api_app)
    await login_as(client, await make_user(UserRole.CHUYEN_VIEN))
    assert (await client.get(SETS)).status_code == 200
    assert (await client.get(f"{SETS}/{tmpl}")).status_code == 200
    assert (await client.post(SETS, json={"name": "X"})).status_code == 403
    assert (await client.put(f"{SETS}/{tmpl}", json={"items": []})).status_code == 403

    await login_as(client, await make_user(UserRole.LANH_DAO))
    assert (await client.get(SETS)).status_code == 403
    assert (await client.get(f"{SETS}/{tmpl}")).status_code == 403

    client.cookies.clear()
    assert (await client.get(SETS)).status_code == 401


async def test_tao_bo_mau_rong_va_nhan_ban(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    src = await _new_template(client, tree(FORMULA_ITEM))
    r = await client.post(SETS, json={"name": "  Bản sao  ", "source_set_id": src["id"]})
    assert r.status_code == 201
    copy = r.json()
    assert copy["name"] == "Bản sao" and copy["is_template"] and copy["source_set_id"] == src["id"]
    assert [i["code"] for i in copy["items"]] == ["1", "1.1", "1.2"]
    assert copy["items"][2]["params"]["formula"].startswith("round_vnd")
    assert {i["id"] for i in copy["items"]}.isdisjoint({i["id"] for i in src["items"]})
    listing = (await client.get(SETS)).json()["items"]
    assert next(x for x in listing if x["id"] == copy["id"])["item_count"] == 3

    bad = await client.post(SETS, json={"name": "X", "source_set_id": str(uuid.uuid4())})
    assert bad.status_code == 400 and "source_set_id" in bad.json()["error"]["details"]
    # Không nhân bản từ bộ của gói
    pkg = await create_package(client, template_set_id=src["id"])
    bad = await client.post(SETS, json={"name": "X", "source_set_id": pkg["criteria_set_id"]})
    assert bad.status_code == 400


async def test_danh_sach_chi_gom_bo_mau(client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI) -> None:
    tmpl = await seed_template(api_app)
    pkg = await create_package(client, template_set_id=str(tmpl))
    ids = [x["id"] for x in (await client.get(SETS)).json()["items"]]
    assert str(tmpl) in ids and pkg["criteria_set_id"] not in ids


# ---- PUT cây: lưu, id ổn định, kiểm hợp lệ -------------------------------------------------------


async def test_put_luu_cay_giu_id_va_dong_bo(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    cs = await _new_template(client, tree(FORMULA_ITEM))
    by_code = {i["code"]: i for i in cs["items"]}
    assert by_code["1.1"]["parent_code"] == "1" and by_code["1.2"]["kind"] == "QUANTITATIVE"

    # Sửa 1.1 (giữ id), xoá 1.2, thêm 1.3, đổi chỗ mã giữa hai dòng không vướng unique
    new_items = [
        {**by_code["1"]},
        {**by_code["1.1"], "title": "Đã sửa", "requires_visual": True, "mandatory": False},
        item("1.3", parent_code="1"),
    ]
    r = await client.put(f"{SETS}/{cs['id']}", json={"name": "Tên mới", "items": new_items})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "Tên mới" and [i["code"] for i in out["items"]] == ["1", "1.1", "1.3"]
    kept = {i["code"]: i for i in out["items"]}
    assert kept["1.1"]["id"] == by_code["1.1"]["id"] and kept["1.1"]["title"] == "Đã sửa"
    assert kept["1.1"]["requires_visual"] is True and kept["1.1"]["mandatory"] is False
    assert kept["1"]["id"] == by_code["1"]["id"]

    swap = [
        {**kept["1"]},
        {**kept["1.1"], "code": "1.3"},
        {**kept["1.3"], "code": "1.1"},
    ]
    r = await client.put(f"{SETS}/{cs['id']}", json={"items": swap})
    assert r.status_code == 200, r.text
    swapped = {i["id"]: i["code"] for i in r.json()["items"]}
    assert swapped[kept["1.1"]["id"]] == "1.3" and swapped[kept["1.3"]["id"]] == "1.1"

    async with api_app.state.db.sessionmaker() as s:
        logs = (
            await s.scalars(
                select(AuditLog)
                .where(AuditLog.action == "CRITERIA_SET_UPDATED", AuditLog.entity_id == uuid.UUID(cs["id"]))
                .order_by(AuditLog.id)
            )
        ).all()
    assert logs[1].before == {"name": cs["name"], "codes": ["1", "1.1", "1.2"]}
    assert logs[1].after == {"name": "Tên mới", "codes": ["1", "1.1", "1.3"]}


@pytest.mark.parametrize(
    ("items", "field", "needle"),
    [
        ([item("1"), item("1")], "items.1.code", "trùng"),
        ([item("1", parent_code="9")], "items.0.parent_code", "cha"),
        ([item("1"), item("1.1", parent_code="1")], "items.1.parent_code", "GROUP"),
        ([item("1", kind="GROUP", parent_code="1")], "items.0.parent_code", "chính nó"),
        (
            [item("1", kind="GROUP", parent_code="2"), item("2", kind="GROUP", parent_code="1")],
            "items",
            "vòng lặp",
        ),
        ([item("1", kind="GROUP", params={"fields": []})], "items.0.kind", "GROUP"),
        ([item("abc")], "items.0.code", ""),
        ([item("1", form="MAU_99")], "items.0.form", ""),
        ([item("1", id=str(uuid.uuid4()))], "items", "id không thuộc"),
        (
            [item("1", params={"fields": [{"key": "A-1", "label": "x", "type": "money"}]})],
            "items.0.params.fields.0.key",
            "",
        ),
        (
            [item("1", params={"fields": [{"key": "a", "label": "x", "type": "money"}] * 2})],
            "items.0.params.fields",
            "trùng",
        ),
        (
            [item("1", params={"fields": [{"key": "a", "label": "x", "type": "kieu_la"}]})],
            "items.0.params.fields.0.type",
            "",
        ),
    ],
)
async def test_put_du_lieu_sai_400(
    client: httpx.AsyncClient, admin: SeedUser, items: list[dict[str, Any]], field: str, needle: str
) -> None:
    cs = await _new_template(client)
    r = await client.put(f"{SETS}/{cs['id']}", json={"items": items})
    assert r.status_code == 400, r.text
    details = r.json()["error"]["details"]
    assert field in details, details
    assert needle in " ".join(details[field])
    assert (await client.get(f"{SETS}/{cs['id']}")).json()["items"] == []  # lỗi không để lại gì


# ---- BR-21: công thức ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "requirement", "fields", "message"),
    [
        ("a >= 8000000000", "Doanh thu ≥ 8.000.000.000 VND", ["a"], None),
        ("a >= 8000000000", "Doanh thu ≥ 8 tỷ đồng", ["a"], None),  # parser số VN
        ("a >= 8000000000", "Doanh thu tối thiểu", ["a"], "Hằng số 8000000000 không có trong yêu cầu"),
        ("a >= 9000000000", "Doanh thu ≥ 8.000.000.000 VND", ["a"], "Hằng số 9000000000"),
        ("a * 100 >= 1", "", ["a"], None),  # hằng chuẩn 100, 1
        ("a >= b", "", ["a"], "không có trong inputs"),  # b chưa khai báo
        ("a + 1", "", ["a"], "đúng/sai"),  # không phải so sánh
        ("a >=", "", ["a"], "cú pháp"),
        ("__import__('os')", "", ["a"], "Công thức không hợp lệ"),
        ("days_between(d1, d2) >= 365", "", ["d1", "d2"], None),
    ],
)
async def test_kiem_tra_cong_thuc(
    client: httpx.AsyncClient,
    admin: SeedUser,
    formula: str,
    requirement: str,
    fields: list[str],
    message: str | None,
) -> None:
    cs = await _new_template(client)
    ftype = "date" if fields[0] == "d1" else "money"
    params = {"fields": [{"key": k, "label": k, "type": ftype} for k in fields], "formula": formula}
    r = await client.put(
        f"{SETS}/{cs['id']}",
        json={"items": [item("1", kind="QUANTITATIVE", requirement=requirement, params=params)]},
    )
    if message is None:
        assert r.status_code == 200, r.text
        assert r.json()["items"][0]["params"]["formula"] == formula
    else:
        assert r.status_code == 400, r.text
        assert message in " ".join(r.json()["error"]["details"]["items.0.params.formula"])


async def test_truong_text_khong_dung_duoc_trong_cong_thuc(
    client: httpx.AsyncClient, admin: SeedUser
) -> None:
    cs = await _new_template(client)
    params = {"fields": [{"key": "ten", "label": "Tên", "type": "text"}], "formula": "ten >= 1"}
    r = await client.put(
        f"{SETS}/{cs['id']}", json={"items": [item("1", kind="QUANTITATIVE", params=params)]}
    )
    assert r.status_code == 400


async def test_params_khong_formula_va_formula_rong(client: httpx.AsyncClient, admin: SeedUser) -> None:
    cs = await _new_template(client)
    params = {"fields": [{"key": "a", "label": "A", "type": "number", "required": False}], "formula": "  "}
    r = await client.put(f"{SETS}/{cs['id']}", json={"items": [item("1", params=params)]})
    assert r.status_code == 200
    saved = r.json()["items"][0]["params"]
    assert saved == {
        "fields": [{"key": "a", "label": "A", "type": "number", "required": False}],
        "formula": None,
    }


# ---- TC-29 / BR-15: nhân bản + khoá ---------------------------------------------------------------


async def test_sua_bo_mau_khong_anh_huong_goi_va_goi_sua_khi_nhap(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    tmpl = await _new_template(client, tree(FORMULA_ITEM))
    pkg = await create_package(client, template_set_id=tmpl["id"])
    pkg_set = (await client.get(f"{SETS}/{pkg['criteria_set_id']}")).json()
    assert pkg_set["package_id"] == pkg["id"] and pkg_set["source_set_id"] == tmpl["id"]
    assert [i["code"] for i in pkg_set["items"]] == ["1", "1.1", "1.2"]
    assert pkg_set["items"][2]["params"]["formula"]  # params được nhân bản

    # Sửa bộ mẫu sau khi tạo gói → bộ gói không đổi
    r = await client.put(f"{SETS}/{tmpl['id']}", json={"items": [item("9", kind="GROUP")]})
    assert r.status_code == 200
    after = (await client.get(f"{SETS}/{pkg['criteria_set_id']}")).json()
    assert [i["code"] for i in after["items"]] == ["1", "1.1", "1.2"]

    # Bộ gói sửa được khi DRAFT, chỉnh ngưỡng trong params
    items = [{k: v for k, v in i.items()} for i in pkg_set["items"]]
    items[2]["requirement"] = "Doanh thu bình quân ≥ 9.000.000.000 VND"
    items[2]["params"]["formula"] = "round_vnd(avg([dt_2023, dt_2024, dt_2025])) >= 9000000000"
    r = await client.put(f"{SETS}/{pkg['criteria_set_id']}", json={"items": items})
    assert r.status_code == 200, r.text
    assert "9000000000" in r.json()["items"][2]["params"]["formula"]

    # Khoá khi gói rời DRAFT (và khi locked_at đặt)
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(Package).where(Package.id == uuid.UUID(pkg["id"])).values(status=PackageStatus.PROCESSING)
        )
        await s.commit()
    r = await client.put(f"{SETS}/{pkg['criteria_set_id']}", json={"items": items})
    assert r.status_code == 409
    assert r.json()["error"]["details"]["guard"] == "CRITERIA_LOCKED"
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(Package).where(Package.id == uuid.UUID(pkg["id"])).values(status=PackageStatus.DRAFT)
        )
        await s.execute(
            update(CriteriaSet)
            .where(CriteriaSet.id == uuid.UUID(pkg["criteria_set_id"]))
            .values(locked_at=func_now())
        )
        await s.commit()
    assert (await client.put(f"{SETS}/{pkg['criteria_set_id']}", json={"items": items})).status_code == 409


def func_now() -> Any:
    from sqlalchemy import func

    return func.now()


async def test_pham_vi_bo_cua_goi(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    tmpl = await seed_template(api_app)
    owner, outsider = await make_user(), await make_user()
    leader = await make_user(UserRole.LANH_DAO)
    await login_as(client, owner)
    pkg = await create_package(client, template_set_id=str(tmpl))
    url = f"{SETS}/{pkg['criteria_set_id']}"
    assert (await client.get(url)).status_code == 200

    await login_as(client, outsider)
    for method in ("GET", "PUT"):
        r = await client.request(method, url, json={"items": []} if method == "PUT" else None)
        assert (r.status_code, r.json()["error"]["code"]) == (404, "PACKAGE_NOT_FOUND")

    await login_as(client, leader)  # lãnh đạo xem được, không sửa
    assert (await client.get(url)).status_code == 200
    assert (await client.put(url, json={"items": []})).status_code == 403
    assert (await client.get(f"{SETS}/{uuid.uuid4()}")).status_code == 404


# ---- Seed ---------------------------------------------------------------------------------------


async def test_seed_bo_mau_cntt_hop_le_va_chay_lai_an_toan(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    async with api_app.state.db.sessionmaker() as s:  # dọn bản của lần chạy trước (DB test dùng chung)
        await s.execute(
            delete(CriteriaSet).where(CriteriaSet.name == TEMPLATE_NAME, CriteriaSet.is_template.is_(True))
        )
        await s.commit()
    settings = api_settings()
    assert await seed(settings) is True
    assert await seed(settings) is False
    listing = (await client.get(SETS)).json()["items"]
    [row] = [x for x in listing if x["name"] == TEMPLATE_NAME]
    assert row["item_count"] == len(ITEMS)
    detail = (await client.get(f"{SETS}/{row['id']}")).json()
    assert {i["form"] for i in detail["items"]} == {"MAU_01", "MAU_02", "MAU_02B"}
    assert any(i["params"] and i["params"]["formula"] for i in detail["items"])
    assert any(i["requires_visual"] for i in detail["items"])
    # Nhân bản được để tạo gói và dùng ngay để start (có tiêu chí không phải GROUP)
    pkg = await create_package(client, template_set_id=row["id"])
    async with api_app.state.db.sessionmaker() as s:
        n = len(
            (
                await s.scalars(
                    select(Criterion.id).where(Criterion.set_id == uuid.UUID(pkg["criteria_set_id"]))
                )
            ).all()
        )
    assert n == len(ITEMS)
    assert PACKAGES


async def test_xoa_nhom_cu_khong_xoa_lan_tieu_chi_con_duoc_giu(
    client: httpx.AsyncClient, admin: SeedUser
) -> None:
    cs = await _new_template(
        client, [item("1", kind="GROUP"), item("2", kind="GROUP"), item("1.1", parent_code="1")]
    )
    ids = {i["code"]: i for i in cs["items"]}
    # Bỏ nhóm "1", chuyển "1.1" sang nhóm "2": tiêu chí giữ nguyên id, không bị xoá theo cha cũ
    r = await client.put(f"{SETS}/{cs['id']}", json={"items": [ids["2"], {**ids["1.1"], "parent_code": "2"}]})
    assert r.status_code == 200, r.text
    out = {i["code"]: i for i in r.json()["items"]}
    assert (
        set(out) == {"2", "1.1"} and out["1.1"]["id"] == ids["1.1"]["id"] and out["1.1"]["parent_code"] == "2"
    )
