"""TASK-014: xem đánh giá + KQ chuyên gia + gửi/duyệt/trả (TC-06, TC-08, TC-19, TC-20, BR-02, BR-16)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from app.models import AuditLog, Bidder, Citation, CriteriaSet, Criterion, Document, Evaluation, Package, Page
from app.models import ToolCall as ToolCallRow
from app.models.enums import (
    AiResult,
    CriteriaForm,
    CriterionKind,
    DocumentKind,
    PackageStatus,
    TextSource,
    ToolOrigin,
    UserRole,
)
from tests.integration.conftest import UserFactory, login_as
from tests.integration.helpers import clear_open_steps, create_package, set_package_status


@dataclass
class World:
    app: FastAPI
    pid: uuid.UUID
    bidder: uuid.UUID
    ev: dict[str, uuid.UUID]  # code → evaluation id


async def _ev(app: FastAPI, wid: uuid.UUID) -> Evaluation:
    async with app.state.db.sessionmaker() as s:
        row = await s.get(Evaluation, wid)
        assert row is not None
        return row


@pytest.fixture
async def world(client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI) -> World:
    await clear_open_steps(api_app)
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(api_app, pid, PackageStatus.EXPERT_REVIEW)
    async with api_app.state.db.sessionmaker() as s:
        bidder = Bidder(package_id=pid, name="Nhà thầu A")
        cset = CriteriaSet(name="Bộ gói", is_template=False, package_id=pid)
        s.add_all([bidder, cset])
        await s.flush()
        doc = Document(
            kind=DocumentKind.EHSDT,
            package_id=pid,
            bidder_id=bidder.id,
            original_name="ehsdt.pdf",
            original_path="x",
            sha256="0" * 64,
            size_bytes=1,
            page_count=1,
        )
        s.add(doc)
        await s.flush()
        s.add(Page(document_id=doc.id, page_number=1, text="Doanh thu 12 tỷ", text_source=TextSource.OCR))
        evs: dict[str, uuid.UUID] = {}
        for i, (code, form, res) in enumerate(
            [("1", CriteriaForm.MAU_01, AiResult.DAT), ("2", CriteriaForm.MAU_02, AiResult.CAN_LAM_RO)]
        ):
            crit = Criterion(
                set_id=cset.id,
                form=form,
                code=code,
                title=f"TC {code}",
                requirement="yc",
                kind=CriterionKind.QUALITATIVE,
                sort_order=i,
            )
            s.add(crit)
            await s.flush()
            e = Evaluation(bidder_id=bidder.id, criterion_id=crit.id, ai_result=res, ai_changed=True)
            s.add(e)
            await s.flush()
            evs[code] = e.id
            if code == "1":
                s.add(
                    Citation(
                        evaluation_id=e.id,
                        document_id=doc.id,
                        file_name="ehsdt.pdf",
                        page_number=1,
                        exact_quote="Doanh thu 12 tỷ",
                        quote_verified=True,
                    )
                )
                s.add(
                    ToolCallRow(
                        evaluation_id=e.id,
                        seq=1,
                        origin=ToolOrigin.AGENT,
                        expression="a>=b",
                        inputs={},
                        result="True",
                    )
                )
        await s.execute(update(Package).where(Package.id == pid).values(criteria_set_id=cset.id))
        await s.commit()
        bidder_id = bidder.id
    return World(api_app, pid, bidder_id, evs)


def _list_url(w: World, form: str | None = None) -> str:
    base = f"/api/v1/packages/{w.pid}/bidders/{w.bidder}/evaluations"
    return f"{base}?form={form}" if form else base


def _expert(eid: uuid.UUID) -> str:
    return f"/api/v1/evaluations/{eid}/expert"


async def test_liet_ke_co_citation_tool_call_va_loc_theo_form(
    client: httpx.AsyncClient, world: World
) -> None:
    r = await client.get(_list_url(world))
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["criterion"]["code"] for i in items] == ["1", "2"]
    first = items[0]
    assert first["citations"][0]["text_source"] == "OCR" and first["citations"][0]["quote_verified"] is True
    assert first["tool_calls"][0]["origin"] == "AGENT"
    r = await client.get(_list_url(world, "MAU_02"))
    assert [i["criterion"]["code"] for i in r.json()["items"]] == ["2"]
    assert (await client.get(_list_url(world, "MAU_99"))).status_code == 400


async def test_nha_thau_goi_khac_404(client: httpx.AsyncClient, world: World) -> None:
    other = uuid.UUID(str((await create_package(client))["id"]))
    r = await client.get(f"/api/v1/packages/{other}/bidders/{world.bidder}/evaluations")
    assert r.status_code == 404


async def test_ngoai_phan_cong_404_inv8(
    client: httpx.AsyncClient, make_user: UserFactory, world: World
) -> None:
    await login_as(client, await make_user())
    assert (await client.get(_list_url(world))).status_code == 404
    r = await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    assert r.status_code == 404


async def test_ket_qua_chuyen_gia_trung_ai_khong_can_nhan_xet_va_audit(
    client: httpx.AsyncClient, world: World
) -> None:
    r = await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["expert_result"] == "DAT" and body["ai_changed"] is False and body["reviewed_at"]
    ev = await _ev(world.app, world.ev["1"])
    assert ev.ai_result is AiResult.DAT  # không ghi đè cột AI
    async with world.app.state.db.sessionmaker() as s:
        [log] = (await s.scalars(select(AuditLog).where(AuditLog.entity_id == ev.id))).all()
    assert log.action == "EXPERT_RESULT_SET"
    assert log.before == {"expert_result": None, "expert_comment": None}
    assert log.after is not None and log.after["expert_result"] == "DAT"


async def test_khac_ai_can_nhan_xet_tc19(client: httpx.AsyncClient, world: World) -> None:
    for payload in (
        {"expert_result": "KHONG_DAT"},
        {"expert_result": "KHONG_DAT", "expert_comment": "ngắn"},
        {"expert_result": "DAT", "expert_comment": "   "},  # AI = CAN_LAM_RO, vẫn tính là khác
    ):
        eid = world.ev["1"] if payload["expert_result"] == "KHONG_DAT" else world.ev["2"]
        r = await client.put(_expert(eid), json=payload)
        assert r.status_code == 422 and r.json()["error"]["code"] == "COMMENT_REQUIRED", payload
    r = await client.put(
        _expert(world.ev["1"]),
        json={"expert_result": "KHONG_DAT", "expert_comment": "Thiếu hợp đồng tương tự"},
    )
    assert r.status_code == 200 and r.json()["expert_comment"] == "Thiếu hợp đồng tương tự"
    async with world.app.state.db.sessionmaker() as s:
        n = len((await s.scalars(select(AuditLog).where(AuditLog.entity_id == world.ev["1"]))).all())
    assert n == 1  # các lần bị từ chối không ghi audit


async def test_ghi_lai_luu_before_after(client: httpx.AsyncClient, world: World) -> None:
    await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    await client.put(
        _expert(world.ev["1"]), json={"expert_result": "KHONG_DAT", "expert_comment": "Sửa sau khi đối chiếu"}
    )
    async with world.app.state.db.sessionmaker() as s:
        logs = (
            await s.scalars(select(AuditLog).where(AuditLog.entity_id == world.ev["1"]).order_by(AuditLog.id))
        ).all()
    assert logs[-1].before is not None and logs[-1].before["expert_result"] == "DAT"
    assert logs[-1].after is not None and logs[-1].after["expert_result"] == "KHONG_DAT"


@pytest.mark.parametrize("status", [PackageStatus.PROCESSING, PackageStatus.LEADER_REVIEW])
async def test_chi_ghi_o_expert_review(
    client: httpx.AsyncClient, world: World, status: PackageStatus
) -> None:
    await set_package_status(world.app, world.pid, status)
    r = await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    assert r.status_code == 409 and r.json()["error"]["details"]["guard"] == "NOT_EXPERT_REVIEW"


async def test_lanh_dao_khong_ghi_duoc_403(
    client: httpx.AsyncClient, make_user: UserFactory, world: World
) -> None:
    await login_as(client, await make_user(UserRole.LANH_DAO))
    assert (await client.get(_list_url(world))).status_code == 200
    r = await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    assert r.status_code == 403


async def test_goi_completed_khoa_tc06(client: httpx.AsyncClient, world: World) -> None:
    await set_package_status(world.app, world.pid, PackageStatus.COMPLETED)
    r = await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    assert r.status_code == 409
    assert (await _ev(world.app, world.ev["1"])).expert_result is None


async def test_du_lieu_sai_va_khong_ton_tai(client: httpx.AsyncClient, world: World) -> None:
    assert (await client.put(_expert(world.ev["1"]), json={"expert_result": "UNCERTAIN"})).status_code == 400
    assert (
        await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT", "x": 1})
    ).status_code == 400
    assert (await client.put(_expert(uuid.uuid4()), json={"expert_result": "DAT"})).status_code == 404


async def test_luong_gui_duyet_tra_ve_tc20(
    client: httpx.AsyncClient, make_user: UserFactory, world: World
) -> None:
    submit = f"/api/v1/packages/{world.pid}/submit"
    r = await client.post(submit)
    assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_INCOMPLETE"
    assert r.json()["error"]["details"]["unreviewed"] == 2

    await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    await client.put(
        _expert(world.ev["2"]), json={"expert_result": "DAT", "expert_comment": "Đã đối chiếu bản gốc"}
    )
    r = await client.post(submit)
    assert r.status_code == 200 and r.json()["status"] == "LEADER_REVIEW"

    # Sau khi gửi, chuyên viên không sửa được nữa
    r = await client.put(_expert(world.ev["1"]), json={"expert_result": "DAT"})
    assert r.status_code == 409

    await login_as(client, await make_user(UserRole.LANH_DAO))
    r = await client.post(f"/api/v1/packages/{world.pid}/return", json={"reason": "ngắn"})
    assert r.status_code == 400
    r = await client.post(f"/api/v1/packages/{world.pid}/return", json={"reason": "Cần xem lại tiêu chí 2"})
    assert r.status_code == 200 and r.json()["status"] == "EXPERT_REVIEW"
    # Trả về giữ nguyên KQ chuyên gia đã ghi
    assert (await _ev(world.app, world.ev["1"])).expert_result is not None
