"""TASK-013: đánh giá Mẫu 01 bằng Agent + hậu kiểm (TC-01, 10, 13, 14, 37, 38, BR-19, BR-21, BR-08)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from app.core.llm_client import CallContext, LlmClient
from app.models import (
    AuditLog,
    Bidder,
    Chunk,
    Citation,
    CriteriaSet,
    Criterion,
    Document,
    Evaluation,
    Package,
    Page,
    PipelineStep,
)
from app.models import ToolCall as ToolCallRow
from app.models.enums import (
    AiResult,
    ChunkScope,
    CriteriaForm,
    CriterionKind,
    DocumentKind,
    ExpertResult,
    PackageStatus,
    StepType,
    ToolOrigin,
)
from app.services import evaluation, ingest
from app.services.llm_usage import DbUsageRecorder
from app.services.pii_store import DbTokenStore
from app.workers import handlers
from app.workers.runner import Worker
from tests.fakes.fake_llm import FakeLlm, tool_call_message
from tests.integration.conftest import UserFactory, login_as
from tests.integration.helpers import clear_open_steps, create_package, set_package_status

REQ = "Doanh thu bình quân tối thiểu 10.000.000.000 đồng"
PAGE1 = "Doanh thu bình quân 3 năm của nhà thầu: 12.500.000.000 đồng theo báo cáo tài chính."
PAGE2 = "Hợp đồng tương tự đã hoàn thành ngày 15/03/2024."
QUOTE = "12.500.000.000 đồng"


@dataclass
class Seed:
    app: FastAPI
    pid: uuid.UUID
    bidder: uuid.UUID
    docs: dict[str, uuid.UUID]
    crit: dict[str, uuid.UUID]
    fake: FakeLlm

    def llm(self) -> LlmClient:
        sm = self.app.state.db.sessionmaker
        return LlmClient(
            self.app.state.settings,
            store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
            usage_recorder=DbUsageRecorder(sm),
            http_client=self.fake.client(),
        )

    async def run(self, code: str) -> AiResult:
        llm = self.llm()
        try:
            return await evaluation.evaluate_criterion(
                sessionmaker=self.app.state.db.sessionmaker,
                llm=llm,
                settings=self.app.state.settings,
                package_id=self.pid,
                bidder_id=self.bidder,
                criterion_id=self.crit[code],
                step_id=None,
            )
        finally:
            await llm.aclose()

    async def ev(self, code: str) -> Evaluation:
        async with self.app.state.db.sessionmaker() as s:
            row = await s.scalar(
                select(Evaluation).where(
                    Evaluation.bidder_id == self.bidder, Evaluation.criterion_id == self.crit[code]
                )
            )
            assert row is not None
            return row

    async def rows(self, model: Any, code: str) -> list[Any]:
        ev = await self.ev(code)
        async with self.app.state.db.sessionmaker() as s:
            return list((await s.scalars(select(model).where(model.evaluation_id == ev.id))).all())


def final(result: str, *, quote: str = QUOTE, value: str = "12.500.000.000", **extra: Any) -> str:
    cite = {"file_id": "F2", "page_number": 1, "exact_quote": quote}
    body = {
        "result": result,
        "reason": "Đủ điều kiện",
        "extracted_fields": [{"key": "dt", "value": value, "type": "money", "citations": [cite]}],
        "citations": [cite],
        "calculation_steps": [],
        "legal_refs": [],
        **extra,
    }
    return json.dumps(body, ensure_ascii=False)


async def _add_doc(
    app: FastAPI, pid: uuid.UUID, kind: DocumentKind, bidder: uuid.UUID | None, pages: list[str]
) -> uuid.UUID:
    async with app.state.db.sessionmaker() as s:
        doc = Document(
            kind=kind,
            package_id=pid,
            bidder_id=bidder,
            original_name=f"{kind.value.lower()}.pdf",
            original_path="x",
            sha256="0" * 64,
            size_bytes=1,
            page_count=len(pages),
        )
        s.add(doc)
        await s.flush()
        for n, text in enumerate(pages, start=1):
            s.add(Page(document_id=doc.id, page_number=n, text=text))
        await s.commit()
        return doc.id


async def _add_chunks(app: FastAPI, doc_id: uuid.UUID, pages: list[str]) -> None:
    async with app.state.db.sessionmaker() as s:
        s.add_all(
            Chunk(
                document_id=doc_id,
                scope=ChunkScope.PACKAGE,
                page_start=n,
                page_end=n,
                text=t,
                embedding=[0.01] * 1024,
                meta={},
            )
            for n, t in enumerate(pages, start=1)
        )
        await s.commit()


@pytest.fixture
async def seed(
    client: httpx.AsyncClient,
    make_user: UserFactory,
    api_app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> Seed:
    await clear_open_steps(api_app)
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(api_app, pid, PackageStatus.PROCESSING)
    fake = FakeLlm(dim=1024, default_reply="không hợp lệ")
    async with api_app.state.db.sessionmaker() as s:
        bidder = Bidder(package_id=pid, name="Nhà thầu A", bid_price_vnd=12_500_000_000)
        cset = CriteriaSet(name="Bộ gói", is_template=False, package_id=pid)
        s.add_all([bidder, cset])
        await s.flush()
        crit: dict[str, uuid.UUID] = {}
        specs = [
            ("Q", CriterionKind.QUALITATIVE, None, False),
            (
                "N",
                CriterionKind.QUANTITATIVE,
                {"fields": [{"key": "dt", "label": "DT", "type": "money"}]},
                False,
            ),
            ("V", CriterionKind.QUALITATIVE, None, True),
            (
                "F",
                CriterionKind.QUANTITATIVE,
                {"fields": [{"key": "dt", "label": "DT", "type": "money"}], "formula": "dt >= 10000000000"},
                False,
            ),
        ]
        for i, (code, kind, params, visual) in enumerate(specs):
            c = Criterion(
                set_id=cset.id,
                form=CriteriaForm.MAU_01,
                code=code,
                title=f"Tiêu chí doanh thu {code}",
                requirement=REQ,
                kind=kind,
                params=params,
                requires_visual=visual,
                sort_order=i,
            )
            s.add(c)
            await s.flush()
            crit[code] = c.id
        await s.execute(update(Package).where(Package.id == pid).values(criteria_set_id=cset.id))
        await s.commit()
        bidder_id = bidder.id
    hsmt = await _add_doc(api_app, pid, DocumentKind.HSMT, None, ["Yêu cầu về năng lực tài chính."])
    ehsdt = await _add_doc(api_app, pid, DocumentKind.EHSDT, bidder_id, [PAGE1, PAGE2])
    await _add_chunks(api_app, hsmt, ["Yêu cầu về năng lực tài chính."])
    await _add_chunks(api_app, ehsdt, [PAGE1, PAGE2])

    def _make_llm(ctx: Any) -> LlmClient:
        sm = api_app.state.db.sessionmaker
        return LlmClient(
            ctx.settings,
            store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
            usage_recorder=DbUsageRecorder(sm),
            http_client=fake.client(),
        )

    monkeypatch.setattr(handlers, "make_llm", _make_llm)
    return Seed(api_app, pid, bidder_id, {"hsmt": hsmt, "ehsdt": ehsdt}, crit, fake)


# ---- Định tính -----------------------------------------------------------------------------------


async def test_dinh_tinh_dat_co_citation_da_xac_minh(seed: Seed) -> None:
    seed.fake.chat_script = [final("DAT")]
    assert await seed.run("Q") == AiResult.DAT
    ev = await seed.ev("Q")
    assert ev.uncertain_reasons == [] and ev.prompt_version == evaluation.PROMPT_VERSION
    cites = await seed.rows(Citation, "Q")
    assert cites and all(c.quote_verified for c in cites)
    assert {(c.file_name, c.page_number) for c in cites} == {("ehsdt.pdf", 1)}
    assert "<<<TAI_LIEU" in seed.fake.sent_text()  # nội dung hồ sơ nằm trong khối dữ liệu có rào


async def test_quote_bia_chuyen_can_lam_ro_tc10(seed: Seed) -> None:
    seed.fake.chat_script = [final("DAT", quote="Doanh thu 99.000.000.000 đồng")]
    assert await seed.run("Q") == AiResult.CAN_LAM_RO
    ev = await seed.ev("Q")
    assert "QUOTE_NOT_FOUND" in ev.uncertain_reasons
    assert not any(c.quote_verified for c in await seed.rows(Citation, "Q"))


async def test_gia_tri_khong_khop_quote_tc13(seed: Seed) -> None:
    seed.fake.chat_script = [final("DAT", value="20.000.000.000")]
    assert await seed.run("Q") == AiResult.CAN_LAM_RO
    assert "VALUE_NOT_IN_QUOTE" in (await seed.ev("Q")).uncertain_reasons


async def test_agent_tra_sai_schema_thanh_schema_invalid(seed: Seed) -> None:
    assert await seed.run("Q") == AiResult.CAN_LAM_RO  # default_reply không phải JSON
    assert (await seed.ev("Q")).uncertain_reasons == ["SCHEMA_INVALID"]


async def test_visual_khong_goi_agent(seed: Seed) -> None:
    assert await seed.run("V") == AiResult.CAN_LAM_RO
    ev = await seed.ev("V")
    assert ev.uncertain_reasons == ["VISUAL_CHECK_REQUIRED"] and "F2" in ev.ai_reason
    assert seed.fake.bodies() == []  # không gọi chat


# ---- Định lượng / công cụ --------------------------------------------------------------------------


def _calc(result_expr: str = "dt >= 10000000000", value: str = "12500000000") -> dict[str, Any]:
    return tool_call_message(
        "calculate",
        {
            "expression": result_expr,
            "inputs": {"dt": {"type": "money", "value": value, "field_path": "dt"}},
        },
    )


async def test_dinh_luong_co_tool_call_phat_lai_khop(seed: Seed) -> None:
    final_ok = final("DAT", calculation_steps=[{"description": "So sánh", "result": "True"}])
    seed.fake.chat_script = [_calc(), final_ok]
    assert await seed.run("N") == AiResult.DAT
    ev = await seed.ev("N")
    assert ev.replay_ok is True
    [call] = await seed.rows(ToolCallRow, "N")
    assert (call.origin, call.result, call.replay_match) == (ToolOrigin.AGENT, "True", True)


async def test_dinh_luong_khong_goi_tool_tc01(seed: Seed) -> None:
    seed.fake.chat_script = [final("DAT")]
    assert await seed.run("N") == AiResult.CAN_LAM_RO
    assert "REPLAY_MISMATCH" in (await seed.ev("N")).uncertain_reasons


async def test_hang_so_bia_bi_chan(seed: Seed) -> None:
    seed.fake.chat_script = [_calc("dt >= 5000000000"), final("DAT")]
    assert await seed.run("N") == AiResult.CAN_LAM_RO
    assert "REPLAY_MISMATCH" in (await seed.ev("N")).uncertain_reasons


async def test_cong_thuc_do_code_chay_va_quyet(seed: Seed) -> None:
    seed.fake.chat_script = [final("KHONG_DAT")]  # agent sai, code chạy công thức → True
    assert await seed.run("F") == AiResult.DAT
    [call] = await seed.rows(ToolCallRow, "F")
    assert call.origin == ToolOrigin.FORMULA and call.expression == "dt >= 10000000000"


async def test_gia_du_thau_lech_br22(seed: Seed) -> None:
    async with seed.app.state.db.sessionmaker() as s:
        await s.execute(update(Bidder).where(Bidder.id == seed.bidder).values(bid_price_vnd=1))
        await s.commit()
    seed.fake.chat_script = [
        final("DAT").replace('"key": "dt"', '"key": "gia_du_thau"'),
    ]
    assert await seed.run("Q") == AiResult.CAN_LAM_RO
    assert "INPUT_MISMATCH" in (await seed.ev("Q")).uncertain_reasons


# ---- Công cụ đọc & phạm vi ------------------------------------------------------------------------


async def test_read_page_ngoai_pham_vi_va_khong_vao_tool_calls(seed: Seed) -> None:
    async with seed.app.state.db.sessionmaker() as s:
        scope = await evaluation.load_scope(s, seed.pid, seed.bidder)
    llm = seed.llm()
    tools = evaluation.AgentTools(
        seed.app.state.db.sessionmaker,
        llm,
        CallContext(package_id=seed.pid),
        seed.app.state.settings,
        scope,
    )
    try:
        assert (
            json.loads(await tools.run("read_page", '{"file_id":"F9","page":1}'))["error"] == "OUT_OF_SCOPE"
        )
        assert (
            json.loads(await tools.run("read_page", '{"file_id":"F2","page":9}'))["error"] == "PAGE_NOT_FOUND"
        )
        assert PAGE1 in await tools.run("read_page", '{"file_id":"F2","page":1}')
        assert (
            json.loads(await tools.run("parse_value", '{"text":"1.234.567","type":"money"}'))["value"]
            == "1234567"
        )
        assert (
            json.loads(await tools.run("parse_value", '{"text":"abc","type":"date"}'))["error"]
            == "PARSE_FAILED"
        )
        assert len(json.loads(await tools.run("list_documents", "{}"))) == 2
    finally:
        await llm.aclose()
    assert tools.calls == []  # công cụ đọc không ghi tool_calls


# ---- BR-19 ----------------------------------------------------------------------------------------


async def test_chay_lai_doi_ket_qua_xoa_expert_va_audit_br19(seed: Seed) -> None:
    seed.fake.chat_script = [final("DAT")]
    assert await seed.run("Q") == AiResult.DAT
    ev = await seed.ev("Q")
    async with seed.app.state.db.sessionmaker() as s:
        await s.execute(
            update(Evaluation).where(Evaluation.id == ev.id).values(expert_result=ExpertResult.DAT)
        )
        await s.commit()

    seed.fake.chat_script = [final("DAT")]  # không đổi → giữ expert_result
    await seed.run("Q")
    again = await seed.ev("Q")
    assert again.expert_result == ExpertResult.DAT and again.ai_changed is False

    seed.fake.chat_script = [final("DAT", quote="bịa hoàn toàn không có trong trang")]  # → CẦN LÀM RÕ
    assert await seed.run("Q") == AiResult.CAN_LAM_RO
    changed = await seed.ev("Q")
    assert changed.expert_result is None and changed.ai_changed is True
    async with seed.app.state.db.sessionmaker() as s:
        logs = (await s.scalars(select(AuditLog).where(AuditLog.entity_id == ev.id))).all()
    assert [log.action for log in logs] == ["AI_RESULT_CHANGED"]


# ---- Tạo EVALUATE (BR-08) và chạy qua worker -----------------------------------------------------------


async def test_evaluate_chi_tao_khi_mọi_embed_xong_va_chay_het(seed: Seed) -> None:
    seed.fake.chat_script = []  # mọi câu trả lời là chuỗi không hợp lệ → CAN_LAM_RO, vẫn phải hoàn tất
    from tests.integration.helpers import add_step

    async with seed.app.state.db.sessionmaker() as s:
        await s.execute(PipelineStep.__table__.delete().where(PipelineStep.package_id == seed.pid))
        await s.commit()
    # HSMT EMBED trước: nhà thầu còn EMBED mở → chưa được tạo EVALUATE
    await add_step(
        seed.app,
        seed.pid,
        StepType.EMBED_BATCH,
        ingest.batch_key(seed.docs["hsmt"], 1, 1),
        document_id=seed.docs["hsmt"],
    )
    await add_step(
        seed.app,
        seed.pid,
        StepType.EMBED_BATCH,
        ingest.batch_key(seed.docs["ehsdt"], 1, 2),
        document_id=seed.docs["ehsdt"],
        bidder_id=seed.bidder,
    )
    reg: dict[Any, Any] = {}
    handlers.register(reg)
    worker = Worker(seed.app.state.db, seed.app.state.settings, reg, poll_s=0.05)
    import asyncio

    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    try:
        for _ in range(300):
            async with seed.app.state.db.sessionmaker() as s:
                status = await s.scalar(select(Package.status).where(Package.id == seed.pid))
            if status is not PackageStatus.PROCESSING:
                break
            await asyncio.sleep(0.1)
    finally:
        stop.set()
        await asyncio.wait_for(task, 20)
    async with seed.app.state.db.sessionmaker() as s:
        evals = (await s.scalars(select(Evaluation).where(Evaluation.bidder_id == seed.bidder))).all()
        steps = (
            await s.scalars(
                select(PipelineStep).where(
                    PipelineStep.package_id == seed.pid, PipelineStep.step_type == StepType.EVALUATE
                )
            )
        ).all()
        status = await s.scalar(select(Package.status).where(Package.id == seed.pid))
    assert len(steps) == 4 and len(evals) == 4  # một EVALUATE mỗi tiêu chí, không trùng
    assert status is PackageStatus.EXPERT_REVIEW


# ---- Mẫu 02B: PII hoàn nguyên (DEC-057, DEC-075) -------------------------------------------------


async def test_mau02b_llm_chi_thay_token_cccd_excel_co_so_that(seed: Seed) -> None:
    import re
    from datetime import datetime
    from io import BytesIO

    from openpyxl import load_workbook

    from app.services.excel.load import load_report
    from app.services.excel.mau02b import build_mau02b

    cccd = "001090000123"  # dữ liệu sinh
    page = f"Chủ nhiệm dự án: Nguyễn Văn Thử, số CCCD {cccd}, kinh nghiệm 7 năm."
    async with seed.app.state.db.sessionmaker() as s:
        await s.execute(
            update(Page)
            .where(Page.document_id == seed.docs["ehsdt"], Page.page_number == 2)
            .values(text=page)
        )
        await s.execute(
            update(Chunk)
            .where(Chunk.document_id == seed.docs["ehsdt"], Chunk.page_start == 2)
            .values(text=page)
        )
        set_id = await s.scalar(select(Package.criteria_set_id).where(Package.id == seed.pid))
        c = Criterion(
            set_id=set_id,
            form=CriteriaForm.MAU_02B,
            code="1",
            title="Chủ nhiệm dự án",
            requirement="01 người, có CCCD và kinh nghiệm",
            kind=CriterionKind.QUALITATIVE,  # chỉ trích trường; định lượng cần phép tính phát lại
            params={
                "fields": [
                    {"key": "ns1_ho_ten", "label": "Họ tên", "type": "text"},
                    {"key": "ns1_cccd", "label": "CCCD", "type": "text"},
                ]
            },
            sort_order=99,
        )
        s.add(c)
        await s.commit()
        seed.crit["P"] = c.id

    def reply(body: dict[str, Any]) -> str:
        sent = json.dumps(body, ensure_ascii=False)
        token = re.search(r"\[CCCD_\d+\]", sent)
        assert token and cccd not in sent  # INV-7: LLM chỉ thấy token
        cite = {"file_id": "F2", "page_number": 2, "exact_quote": f"số CCCD {token.group(0)}"}
        name_cite = {"file_id": "F2", "page_number": 2, "exact_quote": "Nguyễn Văn Thử"}
        return json.dumps(
            {
                "result": "DAT",
                "reason": "Có nhân sự đề xuất",
                "extracted_fields": [
                    {
                        "key": "ns1_ho_ten",
                        "value": "Nguyễn Văn Thử",
                        "type": "text",
                        "citations": [name_cite],
                    },
                    {"key": "ns1_cccd", "value": token.group(0), "type": "text", "citations": [cite]},
                ],
                "citations": [cite],
                "calculation_steps": [],
                "legal_refs": [],
            },
            ensure_ascii=False,
        )

    seed.fake.chat_script = [reply]
    assert await seed.run("P") == AiResult.DAT, (await seed.ev("P")).uncertain_reasons
    ev = await seed.ev("P")
    assert ev.extracted_fields["ns1_cccd"]["value"] == cccd
    assert cccd not in seed.fake.sent_text()

    async with seed.app.state.db.sessionmaker() as s:
        report = await load_report(s, seed.pid, datetime(2026, 3, 5))
    bidder = report.bidders[0]
    assert [r.code for r in bidder.rows02b] == ["1"]
    ws = load_workbook(BytesIO(build_mau02b(report, bidder))).active
    assert cccd in [c.value for row in ws.iter_rows() for c in row]
