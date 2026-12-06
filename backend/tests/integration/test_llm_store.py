"""TASK-008: `DbTokenStore` (pii_tokens) và `DbUsageRecorder` (llm_usage) trên Postgres thật."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from app.core.llm_client import CallContext, LlmClient
from app.models import LlmUsage, PiiToken
from app.models.enums import LlmRole, PiiKind
from app.services import pii
from app.services.llm_usage import DbUsageRecorder, UsageRecord
from app.services.pii_store import DbTokenStore
from tests.fakes.fake_llm import FakeLlm
from tests.integration.conftest import SeedUser, UserFactory, api_settings, login_as
from tests.integration.helpers import create_package


async def _package(client: httpx.AsyncClient, make_user: UserFactory) -> uuid.UUID:
    user: SeedUser = await make_user()
    await login_as(client, user)
    return uuid.UUID(str((await create_package(client))["id"]))


async def test_token_on_dinh_theo_goi_va_khong_lan_giua_goi(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    sm = api_app.state.db.sessionmaker
    p1, p2 = await _package(client, make_user), await _package(client, make_user)
    s1, s2 = DbTokenStore(sm, p1), DbTokenStore(sm, p2)
    out = await pii.anonymize("CCCD: 001203004567; CCCD: 079203001234; lại CCCD: 001203004567", s1)
    assert out == "CCCD: [CCCD_1]; CCCD: [CCCD_2]; lại CCCD: [CCCD_1]"
    # Gói khác đếm lại từ 1 và tách bảng ánh xạ
    assert await pii.anonymize("CCCD: 079203001234", s2) == "CCCD: [CCCD_1]"
    assert (await pii.restore("[CCCD_1] [CCCD_2]", s1)).text == "001203004567 079203001234"
    assert (await pii.restore("[CCCD_2]", s2)).unknown_tokens == ("[CCCD_2]",)
    # Store mới (tiến trình khác) đọc lại cùng ánh xạ từ DB
    assert (await pii.restore("[CCCD_1]", DbTokenStore(sm, p1))).text == "001203004567"
    async with sm() as s:
        rows = (await s.scalars(select(PiiToken).where(PiiToken.package_id == p1))).all()
    assert {(r.token, r.kind, r.value) for r in rows} == {
        ("[CCCD_1]", PiiKind.CCCD, "001203004567"),
        ("[CCCD_2]", PiiKind.CCCD, "079203001234"),
    }


async def test_nhieu_store_song_song_khong_trung_token(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    sm = api_app.state.db.sessionmaker
    pid = await _package(client, make_user)
    values = [f"09{i:08d}" for i in range(12)]

    async def one(v: str) -> str:
        return await DbTokenStore(sm, pid).token_for(PiiKind.PHONE, v)

    tokens = await asyncio.gather(
        *(one(v) for v in values + values)
    )  # mỗi giá trị 2 lần, 24 tác vụ tranh nhau
    assert tokens[:12] == tokens[12:]  # cùng giá trị → cùng token
    assert len(set(tokens)) == 12 and all(t.startswith("[SDT_") for t in tokens)


async def test_llm_client_ghi_usage_va_token_vao_db(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    sm = api_app.state.db.sessionmaker
    pid = await _package(client, make_user)
    fake = FakeLlm(dim=4)
    llm = LlmClient(
        api_settings(EMBEDDING_DIM="4"),
        store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
        usage_recorder=DbUsageRecorder(sm),
        http_client=fake.client(),
    )
    await llm.chat([{"role": "user", "content": "CCCD: 001203004567"}], ctx=CallContext(package_id=pid))
    await llm.embed(["email a@x.vn"], ctx=CallContext(package_id=pid))
    assert "001203004567" not in fake.sent_text() and "a@x.vn" not in fake.sent_text()
    async with sm() as s:
        usage = (
            await s.scalars(select(LlmUsage).where(LlmUsage.package_id == pid).order_by(LlmUsage.created_at))
        ).all()
        tokens = {
            t.token for t in (await s.scalars(select(PiiToken).where(PiiToken.package_id == pid))).all()
        }
    assert [(u.role, u.ok) for u in usage] == [(LlmRole.CHAT, True), (LlmRole.EMBEDDING, True)]
    assert usage[0].cost_usd == Decimal("0.000420") and usage[0].prompt_tokens == 11
    assert tokens == {"[CCCD_1]", "[EMAIL_1]"}


async def test_usage_ngoai_goi_va_loi_ghi_khong_lam_hong_loi_goi(api_app: FastAPI) -> None:
    sm = api_app.state.db.sessionmaker
    rec = DbUsageRecorder(sm)
    model = f"bge-{uuid.uuid4().hex[:8]}"
    await rec(UsageRecord(LlmRole.EMBEDDING, model, 5, 0, None, 12, True))  # package_id null = KB/hệ thống
    # step_id không tồn tại vi phạm FK → bị nuốt, không ném lỗi
    await rec(UsageRecord(LlmRole.CHAT, "m", 1, 1, None, 1, True, None, uuid.uuid4()))
    async with sm() as s:
        row = (await s.scalars(select(LlmUsage).where(LlmUsage.model == model))).first()
    assert row is not None and row.package_id is None and row.cost_usd is None
