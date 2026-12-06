"""TASK-017: POST /packages/{id}/exports, GET /exports/{id}, tải zip; worker EXPORT (BR-13, BR-18, INV-8)."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import httpx
import pytest
from fastapi import FastAPI
from openpyxl import load_workbook
from sqlalchemy import select, update

from app.models import AuditLog, Bidder, CriteriaSet, Criterion, Evaluation, Package
from app.models.enums import AiResult, CriteriaForm, CriterionKind, PackageStatus, UserRole
from app.workers import handlers
from app.workers.runner import Worker
from tests.integration.conftest import UserFactory, login_as
from tests.integration.helpers import clear_open_steps, create_package, set_package_status


@dataclass
class World:
    app: FastAPI
    pid: uuid.UUID
    export_dir: Path


async def _run_worker(app: FastAPI, export_id: str) -> None:
    from app.models import PipelineStep
    from app.models.enums import StepStatus, StepType

    reg: dict[Any, Any] = {}
    handlers.register(reg)
    worker = Worker(app.state.db, app.state.settings, reg, poll_s=0.05)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    try:
        for _ in range(200):
            async with app.state.db.sessionmaker() as s:
                st = await s.scalar(
                    select(PipelineStep.status).where(
                        PipelineStep.step_type == StepType.EXPORT, PipelineStep.step_key == export_id
                    )
                )
            if st in (StepStatus.DONE, StepStatus.LOI):
                return
            await asyncio.sleep(0.05)
        raise AssertionError("worker không xử lý xong bước EXPORT")
    finally:
        stop.set()
        await asyncio.wait_for(task, 10)


@pytest.fixture
async def world(client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI, tmp_path: Path) -> World:
    await clear_open_steps(api_app)
    api_app.state.settings = api_app.state.settings.model_copy(update={"EXPORT_DIR": str(tmp_path)})
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(api_app, pid, PackageStatus.EXPERT_REVIEW)
    async with api_app.state.db.sessionmaker() as s:
        cset = CriteriaSet(name="Bộ gói", is_template=False, package_id=pid)
        bidders = [
            Bidder(package_id=pid, name="Công ty Đại Phát"),
            Bidder(package_id=pid, name="Công ty Bình An"),
        ]
        s.add_all([cset, *bidders])
        await s.flush()
        for i, code in enumerate(["1", "2"]):
            crit = Criterion(
                set_id=cset.id,
                form=CriteriaForm.MAU_01,
                code=code,
                title=f"TC {code}",
                requirement="yc",
                kind=CriterionKind.QUALITATIVE,
                sort_order=i,
            )
            s.add(crit)
            await s.flush()
            # Đại Phát: tiêu chí 2 cần làm rõ; Bình An: đạt hết
            res = AiResult.CAN_LAM_RO if (code == "2") else AiResult.DAT
            s.add(Evaluation(bidder_id=bidders[0].id, criterion_id=crit.id, ai_result=res))
            s.add(Evaluation(bidder_id=bidders[1].id, criterion_id=crit.id, ai_result=AiResult.DAT))
        await s.execute(update(Package).where(Package.id == pid).values(criteria_set_id=cset.id))
        await s.commit()
    return World(api_app, pid, tmp_path)


def _post(w: World) -> str:
    return f"/api/v1/packages/{w.pid}/exports"


async def test_xuat_end_to_end_tai_ve_zip_dung_ten_va_noi_dung(
    client: httpx.AsyncClient, world: World
) -> None:
    r = await client.post(_post(world))
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "PROCESSING" and body["is_draft"] is True
    eid = body["id"]
    url = f"/api/v1/exports/{eid}"

    # Chưa chạy worker → chưa tải được
    r = await client.get(f"{url}/download")
    assert r.status_code == 409 and r.json()["error"]["details"]["guard"] == "EXPORT_NOT_READY"

    await _run_worker(world.app, eid)
    r = await client.get(url)
    assert r.json()["status"] == "READY" and r.json()["error"] is None

    r = await client.get(f"{url}/download")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"].endswith('_NHAP.zip"')
    with ZipFile(BytesIO(r.content)) as zf:
        assert sorted(zf.namelist()) == [
            "LamRo_Cong_ty_Dai_Phat.xlsx",
            "Mau01_Cong_ty_Binh_An.xlsx",
            "Mau01_Cong_ty_Dai_Phat.xlsx",
            "TongHop.xlsx",
        ]
        ws = load_workbook(BytesIO(zf.read("Mau01_Cong_ty_Dai_Phat.xlsx"))).active
        assert "(BẢN NHÁP)" in ws["A1"].value
        assert [ws[f"D{r}"].value for r in (8, 9)] == ["x", "-"]
    assert (world.export_dir / str(world.pid) / f"{eid}.zip").is_file()

    async with world.app.state.db.sessionmaker() as s:
        actions = (await s.scalars(select(AuditLog.action).where(AuditLog.entity_id == uuid.UUID(eid)))).all()
    assert "EXPORT_REQUESTED" in actions


async def test_goi_completed_xuat_ban_chinh_thuc(client: httpx.AsyncClient, world: World) -> None:
    await set_package_status(world.app, world.pid, PackageStatus.COMPLETED)
    r = await client.post(_post(world))
    assert r.status_code == 202 and r.json()["is_draft"] is False
    await _run_worker(world.app, r.json()["id"])
    r = await client.get(f"/api/v1/exports/{r.json()['id']}/download")
    assert r.status_code == 200 and "NHAP" not in r.headers["content-disposition"]


@pytest.mark.parametrize("status", [PackageStatus.DRAFT, PackageStatus.PROCESSING])
async def test_goi_chua_co_ket_qua_409(
    client: httpx.AsyncClient, world: World, status: PackageStatus
) -> None:
    await set_package_status(world.app, world.pid, status)
    r = await client.post(_post(world))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE"
    assert r.json()["error"]["details"]["guard"] == "EXPORT_NOT_ALLOWED"


async def test_ngoai_phan_cong_404_inv8(
    client: httpx.AsyncClient, make_user: UserFactory, world: World
) -> None:
    eid = (await client.post(_post(world))).json()["id"]
    await login_as(client, await make_user())
    assert (await client.post(_post(world))).status_code == 404
    for suffix in ("", "/download"):
        r = await client.get(f"/api/v1/exports/{eid}{suffix}")
        assert r.status_code == 404, suffix
    assert (await client.get(f"/api/v1/exports/{uuid.uuid4()}")).status_code == 404


async def test_lanh_dao_xuat_duoc(client: httpx.AsyncClient, make_user: UserFactory, world: World) -> None:
    await login_as(client, await make_user(UserRole.LANH_DAO))
    assert (await client.post(_post(world))).status_code == 202


async def test_chua_dang_nhap_401(client: httpx.AsyncClient, world: World) -> None:
    client.cookies.clear()
    assert (await client.post(_post(world))).status_code == 401
