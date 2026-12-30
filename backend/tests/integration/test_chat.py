"""SCR-12 / DEC-080: hỏi đáp AI theo nhà thầu — trích dẫn xác minh bằng code, luồng riêng mỗi người, phạm vi gói."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from app.api.v1.chat import get_llm
from app.core.llm_client import LlmClient
from app.models import Bidder, ChatMessage, Chunk, Document, Page
from app.models.enums import ChunkScope, DocumentKind, UserRole
from app.services.llm_usage import DbUsageRecorder
from app.services.pii_store import DbTokenStore
from tests.fakes.fake_llm import FakeLlm
from tests.integration.conftest import UserFactory, login_as
from tests.integration.helpers import create_package

PAGE1 = "Doanh thu bình quân 3 năm của nhà thầu: 12.500.000.000 đồng theo báo cáo tài chính."
QUOTE = "12.500.000.000 đồng"


def answer(*cites: tuple[str, int, str]) -> str:
    return json.dumps(
        {
            "answer": "Doanh thu bình quân là 12.500.000.000 đồng.",
            "citations": [{"file_id": f, "page_number": p, "exact_quote": q} for f, p, q in cites],
        },
        ensure_ascii=False,
    )


@pytest.fixture
def fake(api_app: FastAPI) -> FakeLlm:
    fake = FakeLlm(dim=1024)

    async def _llm() -> AsyncIterator[LlmClient]:
        sm = api_app.state.db.sessionmaker
        llm = LlmClient(
            api_app.state.settings,
            store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
            usage_recorder=DbUsageRecorder(sm),
            http_client=fake.client(),
        )
        yield llm
        await llm.aclose()

    api_app.dependency_overrides[get_llm] = _llm
    return fake


async def _seed(client: httpx.AsyncClient, app: FastAPI, make_user: UserFactory) -> tuple[str, str]:
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    async with app.state.db.sessionmaker() as s:
        bidder = Bidder(package_id=pid, name="Nhà thầu A")
        s.add(bidder)
        await s.flush()
        for kind, bid, text in [
            (DocumentKind.HSMT, None, "Yêu cầu doanh thu."),
            (DocumentKind.EHSDT, bidder.id, PAGE1),
        ]:
            doc = Document(
                kind=kind,
                package_id=pid,
                bidder_id=bid,
                original_name=f"{kind.value.lower()}.pdf",
                original_path="x",
                sha256="0" * 64,
                size_bytes=1,
                page_count=1,
            )
            s.add(doc)
            await s.flush()
            s.add(Page(document_id=doc.id, page_number=1, text=text))
            s.add(
                Chunk(
                    document_id=doc.id,
                    scope=ChunkScope.PACKAGE,
                    page_start=1,
                    page_end=1,
                    text=text,
                    embedding=[0.01] * 1024,
                    meta={},
                )
            )
        await s.commit()
        return str(pid), str(bidder.id)


def url(pid: str, bid: str) -> str:
    return f"/api/v1/packages/{pid}/bidders/{bid}/chat"


async def test_hoi_dap_xac_minh_trich_dan_va_luong_rieng(
    client: httpx.AsyncClient, api_app: FastAPI, make_user: UserFactory, fake: FakeLlm
) -> None:
    pid, bid = await _seed(client, api_app, make_user)
    # F1 = HSMT, F2 = E-HSDT (load_scope xếp theo kind)
    fake.chat_script = [
        answer(("F2", 1, QUOTE), ("F2", 1, "15.000.000.000 đồng"), ("F9", 3, "bịa ra hoàn toàn"))
    ]
    r = await client.post(url(pid, bid), json={"question": "  Doanh thu? SĐT 0912345678  "})
    assert r.status_code == 201, r.text
    q, a = r.json()["items"]
    assert (q["role"], q["content"]) == ("user", "Doanh thu? SĐT 0912345678")
    assert a["role"] == "assistant"
    assert [(c["quote_verified"], c["document_id"] is None) for c in a["citations"]] == [
        (True, False),
        (False, False),
        (False, True),
    ]
    sent = fake.sent_text()
    assert "0912345678" not in sent, [
        m for m in fake.requests if "0912345678" in json.dumps(m["body"], ensure_ascii=False)
    ][:1]
    assert PAGE1[:30] in fake.sent_text()  # ngữ cảnh truy hồi có trang hồ sơ

    thread = (await client.get(url(pid, bid))).json()["items"]
    assert [m["id"] for m in thread] == [q["id"], a["id"]]

    # Câu hỏi sau gửi kèm lịch sử
    fake.chat_script = [answer()]
    assert (await client.post(url(pid, bid), json={"question": "Còn gì nữa?"})).status_code == 201
    last = fake.bodies()[-1]["messages"]
    assert any(m["role"] == "assistant" and "12.500.000.000" in m["content"] for m in last)

    # Người khác (Lãnh đạo) có luồng riêng, trống
    await login_as(client, await make_user(UserRole.LANH_DAO))
    assert (await client.get(url(pid, bid))).json()["items"] == []
    # Xoá luồng của mình không đụng luồng người khác
    assert (await client.delete(url(pid, bid))).status_code == 204
    async with api_app.state.db.sessionmaker() as s:
        n = await s.scalar(
            select(func.count()).select_from(ChatMessage).where(ChatMessage.bidder_id == uuid.UUID(bid))
        )
    assert n == 4


async def test_loi_llm_tra_503_khong_luu(
    client: httpx.AsyncClient, api_app: FastAPI, make_user: UserFactory, fake: FakeLlm
) -> None:
    pid, bid = await _seed(client, api_app, make_user)
    fake.errors = [400]
    r = await client.post(url(pid, bid), json={"question": "Doanh thu?"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert (await client.get(url(pid, bid))).json()["items"] == []
    assert (await client.post(url(pid, bid), json={"question": "   "})).status_code == 400


async def test_pham_vi_goi(
    client: httpx.AsyncClient, api_app: FastAPI, make_user: UserFactory, fake: FakeLlm
) -> None:
    pid, bid = await _seed(client, api_app, make_user)
    other_pid, _ = await _seed(client, api_app, make_user)
    assert (await client.get(url(other_pid, bid))).status_code == 404  # nhà thầu của gói khác
    await login_as(client, await make_user())  # CV chưa phân công (INV-8)
    assert (await client.get(url(pid, bid))).status_code == 404
    assert (await client.post(url(pid, bid), json={"question": "x"})).status_code == 404
    assert fake.requests == []


async def test_danh_sach_ban_xuat(
    client: httpx.AsyncClient, api_app: FastAPI, make_user: UserFactory
) -> None:
    pid, _ = await _seed(client, api_app, make_user)
    r = await client.get(f"/api/v1/packages/{pid}/exports")
    assert r.status_code == 200
    assert r.json() == {"items": []}
