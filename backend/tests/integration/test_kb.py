"""TASK-023: Kho tri thức — phiên bản/SUPERSEDED, chunk Điều/Khoản, truy xuất chỉ bản ACTIVE (TC-24, BR-12)."""

from __future__ import annotations

import asyncio
import html
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pymupdf
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.core.llm_client import CallContext, LlmClient
from app.models import AuditLog, Chunk, Document, KbDocument, PipelineStep
from app.models.enums import ChunkScope, DocumentStatus, KbStatus, StepType, UserRole
from app.services.evaluation import AgentTools, Scope
from app.services.llm_usage import DbUsageRecorder
from app.services.pii_store import DbTokenStore
from app.workers import handlers
from app.workers.runner import Handler, Worker
from tests.fakes.fake_llm import FakeLlm
from tests.integration.conftest import UserFactory, api_settings, login_as
from tests.integration.helpers import clear_open_steps

KB = "/api/v1/kb/documents"

V1 = [
    "LUẬT ĐẤU THẦU (bản cũ)",
    "Điều 5. Tư cách hợp lệ của nhà thầu",
    "1. Nhà thầu là tổ chức có đăng ký thành lập theo quy định cũ.",
    "2. Nhà thầu hạch toán tài chính độc lập.",
]
V2 = [
    "LUẬT ĐẤU THẦU (bản mới)",
    "Điều 5. Tư cách hợp lệ của nhà thầu",
    "1. Nhà thầu là tổ chức có đăng ký thành lập, hoạt động hợp pháp theo pháp luật hiện hành.",
    "2. Nhà thầu không đang bị truy cứu trách nhiệm hình sự.",
]


def pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_htmlbox(pymupdf.Rect(50, 50, 550, 800), "".join(f"<p>{html.escape(x)}</p>" for x in lines))
    data: bytes = doc.tobytes()
    doc.close()
    return data


class KbEnv:
    def __init__(self, app: FastAPI, client: httpx.AsyncClient, upload: Path, fake: FakeLlm) -> None:
        self.app, self.client, self.fake = app, client, fake
        self.settings = api_settings(UPLOAD_DIR=str(upload), PDF_BATCH_PAGES=8)
        self.app.state.settings = self.settings

    async def upload(self, key: str, lines: list[str], **form: str) -> httpx.Response:
        data = {"doc_key": key, "title": "Luật Đấu thầu", "kb_type": "LAW", **form}
        return await self.client.post(KB, data=data, files={"file": ("luat.pdf", pdf_bytes(lines))})

    async def doc_status(self, document_id: str) -> DocumentStatus:
        async with self.app.state.db.sessionmaker() as s:
            status = await s.scalar(select(Document.status).where(Document.id == uuid.UUID(document_id)))
            assert status is not None
            return status

    async def ingest(self, document_id: str) -> None:
        reg: dict[StepType, Handler] = {}
        handlers.register(reg)
        worker = Worker(self.app.state.db, self.settings, reg, poll_s=0.05)
        stop = asyncio.Event()
        task = asyncio.create_task(worker.run(stop))
        try:
            for _ in range(300):
                if await self.doc_status(document_id) is not DocumentStatus.PROCESSING:
                    break
                await asyncio.sleep(0.1)
        finally:
            stop.set()
            await asyncio.wait_for(task, 20)
        assert await self.doc_status(document_id) is DocumentStatus.READY

    def tools(self) -> AgentTools:
        sm = self.app.state.db.sessionmaker
        llm = LlmClient(self.settings, usage_recorder=DbUsageRecorder(sm), http_client=self.fake.client())
        return AgentTools(sm, llm, CallContext(), self.settings, Scope(docs={}))


@pytest.fixture
async def env(
    client: httpx.AsyncClient,
    make_user: UserFactory,
    api_app: FastAPI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> KbEnv:
    await clear_open_steps(api_app)
    await login_as(client, await make_user(UserRole.ADMIN))
    fake = FakeLlm(dim=1024)
    sm = api_app.state.db.sessionmaker

    def _make_llm(ctx: Any) -> LlmClient:
        return LlmClient(
            ctx.settings,
            store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
            usage_recorder=DbUsageRecorder(sm),
            http_client=fake.client(),
        )

    monkeypatch.setattr(handlers, "make_llm", _make_llm)
    return KbEnv(api_app, client, tmp_path / "uploads", fake)


async def _chunks(env: KbEnv, document_id: str) -> list[Chunk]:
    async with env.app.state.db.sessionmaker() as s:
        rows = await s.scalars(
            select(Chunk).where(Chunk.document_id == uuid.UUID(document_id)).order_by(Chunk.id)
        )
        return list(rows.all())


async def test_cung_doc_key_hai_lan_v1_superseded_v2_active_va_chi_truy_xuat_v2_tc24(env: KbEnv) -> None:
    key = f"luat-dau-thau-{uuid.uuid4().hex[:8]}"
    # gắn khoá vào nội dung để phân biệt với văn bản do test khác để lại trong DB dùng chung
    r1 = await env.upload(key, [x.replace("cũ.", f"cũ ({key}).") for x in V1], effective_date="2014-07-01")
    assert r1.status_code == 201, r1.text
    v1 = r1.json()
    assert (v1["version"], v1["status"], v1["processing_status"]) == (1, "ACTIVE", "PROCESSING")
    await env.ingest(v1["document_id"])

    r2 = await env.upload(
        key, [x.replace("hành.", f"hành ({key}).") for x in V2], effective_date="2024-01-01"
    )
    assert r2.status_code == 201, r2.text
    v2 = r2.json()
    assert (v2["version"], v2["status"]) == (2, "ACTIVE")
    await env.ingest(v2["document_id"])

    async with env.app.state.db.sessionmaker() as s:
        rows = (await s.scalars(select(KbDocument).where(KbDocument.doc_key == key))).all()
        steps = (
            await s.scalars(
                select(PipelineStep).where(
                    PipelineStep.document_id.in_([uuid.UUID(v1["document_id"]), uuid.UUID(v2["document_id"])])
                )
            )
        ).all()
        audits = (
            await s.scalars(
                select(AuditLog).where(
                    AuditLog.action == "KB_DOCUMENT_UPLOADED", AuditLog.entity_id == uuid.UUID(v2["id"])
                )
            )
        ).all()
    assert {(k.version, k.status) for k in rows} == {(1, KbStatus.SUPERSEDED), (2, KbStatus.ACTIVE)}
    assert steps and all(st.package_id is None for st in steps)  # bước KB không thuộc gói (DEC-074)
    assert len(audits) == 1 and audits[0].before == {"superseded_id": v1["id"], "version": 1}

    old_chunks, new_chunks = await _chunks(env, v1["document_id"]), await _chunks(env, v2["document_id"])
    assert old_chunks and new_chunks
    assert all(c.scope is ChunkScope.KB and c.embedding is not None for c in old_chunks + new_chunks)

    tools = env.tools()
    old_clause = next(c for c in old_chunks if c.meta.get("clause") == "1")
    new_clause = next(c for c in new_chunks if c.meta.get("clause") == "1")
    for query in (old_clause.text, new_clause.text):
        hits = json.loads(await tools.run("search_knowledge", json.dumps({"query": query})))
        assert any(key in h["text"] and h["version"] == 2 for h in hits), hits
        assert not any("quy định cũ" in h["text"] and key in h["text"] for h in hits)  # không trả chunk v1
    best = json.loads(await tools.run("search_knowledge", json.dumps({"query": new_clause.text})))[0]
    assert (best["version"], best["article"], best["clause"]) == (2, "5", "1")

    listed = (await env.client.get(KB)).json()["items"]
    assert [x["version"] for x in listed if x["doc_key"] == key] == [2]
    all_versions = (await env.client.get(KB, params={"include_superseded": True})).json()["items"]
    assert [x["version"] for x in all_versions if x["doc_key"] == key] == [2, 1]


async def test_chi_tiet_co_chunk_dieu_khoan_va_lich_su_phien_ban(env: KbEnv) -> None:
    key = f"nd-{uuid.uuid4().hex[:8]}"
    v1 = (await env.upload(key, V1, kb_type="DECREE")).json()
    await env.ingest(v1["document_id"])
    detail = await env.client.get(f"{KB}/{v1['id']}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["kb_type"] == "DECREE" and body["processing_status"] == "READY" and body["page_count"] == 1
    metas = [(c["meta"]["article"], c["meta"]["clause"]) for c in body["chunks"]]
    assert ("5", "1") in metas and ("5", "2") in metas
    clause1 = next(c for c in body["chunks"] if c["meta"] == {"article": "5", "clause": "1"})
    assert clause1["text"].startswith("Điều 5. Tư cách hợp lệ của nhà thầu\n1.")
    assert [v["version"] for v in body["versions"]] == [1]
    assert (await env.client.get(f"{KB}/{uuid.uuid4()}")).status_code == 404


async def test_kb_khong_goi_ong_an_danh_va_luu_o_thu_muc_kb(env: KbEnv) -> None:
    v1 = (await env.upload(f"tt-{uuid.uuid4().hex[:8]}", V1, kb_type="CIRCULAR")).json()
    await env.ingest(v1["document_id"])
    async with env.app.state.db.sessionmaker() as s:
        doc = await s.get(Document, uuid.UUID(v1["document_id"]))
    assert doc is not None and doc.package_id is None
    assert doc.original_path.startswith("kb/") and (doc.pdf_path or "").startswith("kb/")


async def test_chi_admin_duoc_tai_len_moi_vai_tro_duoc_xem(
    env: KbEnv, client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    for role in (UserRole.CHUYEN_VIEN, UserRole.LANH_DAO):
        await login_as(client, await make_user(role))
        assert (await env.upload("x", V1)).status_code == 403
        assert (await client.get(KB)).status_code == 200


@pytest.mark.parametrize(
    ("form", "field"),
    [({"doc_key": "  "}, "doc_key"), ({"title": ""}, "title"), ({"doc_key": "k" * 101}, "doc_key")],
)
async def test_kiem_tra_du_lieu_dau_vao(env: KbEnv, form: dict[str, str], field: str) -> None:
    r = await env.upload("hop-le", V1, **form)
    assert r.status_code == 400, r.text
    assert field in r.json()["error"]["details"]
