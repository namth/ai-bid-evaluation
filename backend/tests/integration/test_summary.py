"""TASK-026: GET /packages/{id}/summary (BR-17, TC-23) và GET /packages/{id}/llm-usage (DEC-059)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
from fastapi import FastAPI
from sqlalchemy import update

from app.models import Bidder, CriteriaSet, Criterion, Evaluation, LlmUsage, Package
from app.models.enums import (
    AiResult,
    CriteriaForm,
    CriterionKind,
    ExpertResult,
    LlmRole,
    PackageStatus,
    UserRole,
)
from tests.integration.conftest import UserFactory, login_as
from tests.integration.helpers import create_package, set_package_status

PRICES = {"NT A": "1.200.000.000", "NT B": "900.000.000", "NT C": "800.000.000", "NT D": "1.500.000.000"}


async def _world(client: httpx.AsyncClient, make_user: UserFactory, app: FastAPI) -> uuid.UUID:
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(app, pid, PackageStatus.EXPERT_REVIEW)
    async with app.state.db.sessionmaker() as s:
        cset = CriteriaSet(name="Bộ gói", is_template=False, package_id=pid)
        bidders = {n: Bidder(package_id=pid, name=n) for n in PRICES}
        s.add_all([cset, *bidders.values()])
        await s.flush()
        price = Criterion(
            set_id=cset.id,
            form=CriteriaForm.MAU_01,
            code="1",
            title="Giá",
            requirement="yc",
            kind=CriterionKind.QUALITATIVE,
            sort_order=0,
        )
        exp = Criterion(
            set_id=cset.id,
            form=CriteriaForm.MAU_02,
            code="1",
            title="Kinh nghiệm",
            requirement="yc",
            kind=CriterionKind.QUALITATIVE,
            sort_order=1,
        )
        s.add_all([price, exp])
        await s.flush()
        for name, b in bidders.items():
            field = {
                "value": PRICES[name],
                "file_name": "don.pdf",
                "page_number": 1,
                "exact_quote": PRICES[name],
            }
            s.add(
                Evaluation(
                    bidder_id=b.id,
                    criterion_id=price.id,
                    ai_result=AiResult.DAT,
                    extracted_fields={"gia_du_thau": field},
                )
            )
            fail = name == "NT C"  # rẻ nhất nhưng chuyên gia kết luận Mẫu 02 không đạt
            s.add(
                Evaluation(
                    bidder_id=b.id,
                    criterion_id=exp.id,
                    ai_result=AiResult.KHONG_DAT if fail else AiResult.DAT,
                    expert_result=ExpertResult.KHONG_DAT if fail else None,
                    expert_comment="Không đủ hợp đồng tương tự" if fail else None,
                )
            )
        await s.execute(update(Package).where(Package.id == pid).values(criteria_set_id=cset.id))
        await s.commit()
    return pid


async def test_tc23_summary_xep_hang_theo_gia(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    pid = await _world(client, make_user, api_app)
    r = await client.get(f"/api/v1/packages/{pid}/summary")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["forms"] == ["MAU_01", "MAU_02"] and body["is_draft"] is True
    assert [(i["name"], i["price_rank"]) for i in body["items"]] == [
        ("NT B", 1),
        ("NT A", 2),
        ("NT D", 3),
        ("NT C", None),
    ]
    c = body["items"][-1]
    assert c["responsive"] is False and c["fail_count"] == 1
    assert c["conclusions"] == {"MAU_01": "ĐẠT", "MAU_02": "KHÔNG ĐẠT"}
    assert body["items"][0]["bid_price_vnd"] == 900_000_000
    assert body["min_price_vnd"] == 900_000_000 and body["avg_price_vnd"] == 1_200_000_000

    # Lãnh đạo xem được; chuyên viên ngoài phân công → 404 (INV-8)
    await login_as(client, await make_user(UserRole.LANH_DAO))
    assert (await client.get(f"/api/v1/packages/{pid}/summary")).status_code == 200
    await login_as(client, await make_user())
    assert (await client.get(f"/api/v1/packages/{pid}/summary")).status_code == 404


async def test_llm_usage_chi_admin_tong_hop_theo_vai_tro(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    pid = await _world(client, make_user, api_app)
    async with api_app.state.db.sessionmaker() as s:
        s.add_all(
            [
                LlmUsage(
                    package_id=pid,
                    role=LlmRole.CHAT,
                    model="m-chat",
                    prompt_tokens=100,
                    completion_tokens=20,
                    cost_usd=Decimal("0.001500"),
                    latency_ms=900,
                    ok=True,
                ),
                LlmUsage(
                    package_id=pid,
                    role=LlmRole.CHAT,
                    model="m-chat",
                    prompt_tokens=50,
                    completion_tokens=0,
                    cost_usd=None,
                    latency_ms=100,
                    ok=False,
                ),
                LlmUsage(
                    package_id=pid,
                    role=LlmRole.EMBEDDING,
                    model="m-emb",
                    prompt_tokens=400,
                    completion_tokens=0,
                    cost_usd=Decimal("0.000010"),
                    latency_ms=50,
                    ok=True,
                ),
            ]
        )
        await s.commit()
    url = f"/api/v1/packages/{pid}/llm-usage"
    assert (await client.get(url)).status_code == 403  # chuyên viên phụ trách vẫn không xem chi phí

    await login_as(client, await make_user(UserRole.ADMIN))
    r = await client.get(url)
    assert r.status_code == 200, r.text
    body = r.json()
    chat = next(i for i in body["items"] if i["role"] == "CHAT")
    assert chat["calls"] == 2 and chat["failed_calls"] == 1 and chat["prompt_tokens"] == 150
    assert chat["avg_latency_ms"] == 500 and Decimal(chat["cost_usd"]) == Decimal("0.0015")
    assert chat["step_type"] is None
    assert body["total_calls"] == 3 and body["total_prompt_tokens"] == 550
    assert Decimal(body["total_cost_usd"]) == Decimal("0.00151")
    assert (await client.get(f"/api/v1/packages/{uuid.uuid4()}/llm-usage")).status_code == 404
