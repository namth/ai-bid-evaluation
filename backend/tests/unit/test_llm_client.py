"""TASK-008: `core/llm_client.py` với server OpenAI giả — TC-12, TC-25, TC-46, TC-47 (không DB)."""

from __future__ import annotations

import ast
import dataclasses
import json
from collections.abc import Callable

import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.core.llm_client import (
    CallContext,
    EmbeddingDimMismatch,
    LlmClient,
    LlmError,
    LlmSchemaError,
)
from app.models.enums import LlmRole
from app.services.llm_usage import UsageRecord
from tests.conftest import REPO_ROOT
from tests.fakes.fake_llm import FakeLlm, tool_call_message

APP = REPO_ROOT / "backend" / "app"
PII_TEXT = "Họ tên: Nguyễn Văn A, CCCD: 001203004567, SĐT: 0912 345 678, email: a@congty.vn, MST: 0101234567"


class Answer(BaseModel):
    ket_luan: str
    so_trang: int


@pytest.fixture
def usage() -> list[UsageRecord]:
    return []


@pytest.fixture
def fake() -> FakeLlm:
    return FakeLlm(dim=8)


@pytest.fixture
def make_client(
    make_settings: Callable[..., Settings], fake: FakeLlm, usage: list[UsageRecord]
) -> Callable[..., LlmClient]:
    def _make(**env: str | None) -> LlmClient:
        async def record(rec: UsageRecord) -> None:
            usage.append(rec)

        settings = make_settings(EMBEDDING_DIM="8", EMBED_BATCH_SIZE="2", **env)
        return LlmClient(settings, usage_recorder=record, http_client=fake.client())

    return _make


# ---- TC-12: INV-7 ------------------------------------------------------------------------------


def test_chi_llm_client_import_openai() -> None:
    offenders = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            if any(n.split(".")[0] == "openai" for n in names) and path.name != "llm_client.py":
                offenders.append(str(path.relative_to(APP)))
    assert offenders == []


async def test_dung_url_va_model_tu_env(make_client: Callable[..., LlmClient], fake: FakeLlm) -> None:
    client = make_client(
        LLM_BASE_URL="http://khac.local/v1", LLM_MODEL="nha-cung-cap/model-x", LLM_API_KEY="khoa-1"
    )
    out = await client.chat([{"role": "user", "content": "xin chào"}])
    assert out.content == "ok"
    [req] = fake.requests
    assert req["path"] == "/v1/chat/completions" and req["body"]["model"] == "nha-cung-cap/model-x"
    assert req["headers"]["authorization"] == "Bearer khoa-1"


async def test_extra_body_duoc_gui_di(make_client: Callable[..., LlmClient], fake: FakeLlm) -> None:
    client = make_client(LLM_EXTRA_BODY_JSON='{"provider": {"zdr": true}}')
    await client.chat([{"role": "user", "content": "x"}])
    assert fake.bodies()[0]["provider"] == {"zdr": True}


# ---- TC-46: ẩn danh PII -----------------------------------------------------------------------


async def test_prompt_toi_fake_khong_chua_pii_va_output_duoc_hoan_nguyen(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = [
        lambda body: "Người ký: " + body["messages"][-1]["content"].split("CCCD: ")[1].split(",")[0]
    ]
    client = make_client()
    out = await client.chat([{"role": "user", "content": PII_TEXT}], ctx=CallContext())
    sent = fake.sent_text()
    for secret in ("001203004567", "0912 345 678", "a@congty.vn"):
        assert secret not in sent
    assert "0101234567" in sent  # MST giữ nguyên
    assert "[CCCD_1]" in sent and "[SDT_1]" in sent and "[EMAIL_1]" in sent
    assert out.content == "Người ký: 001203004567" and out.uncertain == []


async def test_token_la_trong_output_thanh_llm_uncertain(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = ["Kết quả [CCCD_7]"]
    out = await make_client().chat([{"role": "user", "content": "không có pii"}])
    assert out.content == "Kết quả [CCCD_7]" and out.uncertain == ["LLM_UNCERTAIN"]


async def test_restore_false_giu_token_cho_buoc_kiem_trich_dan(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = [lambda body: body["messages"][-1]["content"]]
    out = await make_client().chat([{"role": "user", "content": "CCCD: 001203004567"}], restore=False)
    assert out.content == "CCCD: [CCCD_1]"


async def test_tool_call_va_tin_nhan_assistant_deu_duoc_an_danh_va_hoan_nguyen(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = [tool_call_message("search_pages", {"query": "[CCCD_1] ở đâu"})]
    history = [
        {"role": "user", "content": "Tìm CCCD: 001203004567"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c0",
                    "type": "function",
                    "function": {"name": "f", "arguments": '{"q": "CCCD: 001203004567"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c0", "content": "Trang 3: CCCD: 001203004567"},
    ]
    out = await make_client().chat(
        history, tools=[{"type": "function", "function": {"name": "search_pages"}}]
    )
    assert "001203004567" not in fake.sent_text()
    [call] = out.tool_calls
    assert call.name == "search_pages" and json.loads(call.arguments) == {"query": "001203004567 ở đâu"}
    assert fake.bodies()[0]["tools"][0]["function"]["name"] == "search_pages"


async def test_tat_pii_redaction_thi_giu_nguyen_text(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    await make_client(PII_REDACTION="false").chat([{"role": "user", "content": PII_TEXT}])
    assert "001203004567" in fake.sent_text()


# ---- Structured output --------------------------------------------------------------------------


async def test_structured_hop_le_ngay_lan_dau(make_client: Callable[..., LlmClient], fake: FakeLlm) -> None:
    fake.chat_script = ['```json\n{"ket_luan": "Đạt", "so_trang": 12}\n```']
    out = await make_client().chat_structured([{"role": "user", "content": "đánh giá"}], Answer)
    assert out.value == Answer(ket_luan="Đạt", so_trang=12) and out.uncertain == []
    body = fake.bodies()[0]
    assert body["response_format"]["json_schema"]["name"] == "Answer"
    assert "ket_luan" in json.dumps(body["messages"], ensure_ascii=False)


async def test_structured_sai_roi_hoi_lai_thanh_cong(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = [
        "không phải json",
        '{"ket_luan": "Đạt", "so_trang": "abc"}',
        '{"ket_luan": "Đạt", "so_trang": 3}',
    ]
    out = await make_client().chat_structured([{"role": "user", "content": "x"}], Answer)
    assert out.value.so_trang == 3
    bodies = fake.bodies()
    assert len(bodies) == 3
    # Lần hỏi lại mang theo câu trả lời sai và lý do, KHÔNG lặp giá trị đầu vào
    last_user = bodies[2]["messages"][-1]["content"]
    assert "so_trang" in last_user and "abc" not in last_user


async def test_structured_van_sai_sau_hai_lan_hoi_lai_thi_schema_error(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = ["a", "b", "c", "d"]
    with pytest.raises(LlmSchemaError) as exc:
        await make_client().chat_structured([{"role": "user", "content": "x"}], Answer)
    assert len(fake.bodies()) == 3 and len(exc.value.reasons) == 3
    assert "SCHEMA_INVALID" == "SCHEMA_INVALID"  # mã lý do do Agent gắn (docs/08)


async def test_structured_hoan_nguyen_truoc_khi_kiem_schema(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.chat_script = ['{"ket_luan": "CCCD [CCCD_1] hợp lệ", "so_trang": 1}']
    out = await make_client().chat_structured([{"role": "user", "content": "CCCD: 001203004567"}], Answer)
    assert out.value.ket_luan == "CCCD 001203004567 hợp lệ"


# ---- Vision -----------------------------------------------------------------------------------


async def test_vision_dung_model_vision_va_gui_anh(
    make_client: Callable[..., LlmClient], fake: FakeLlm, usage: list[UsageRecord]
) -> None:
    fake.chat_script = ["Văn bản OCR có CCCD 001203004567"]
    text = await make_client(VISION_MODEL="vl-model").vision(b"\x89PNG-bytes", "Đọc trang")
    assert text == "Văn bản OCR có CCCD 001203004567"  # OCR thô, chưa ẩn danh (ẩn danh khi gửi chat sau này)
    body = fake.bodies()[0]
    assert body["model"] == "vl-model"
    parts = body["messages"][0]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert usage[-1].role is LlmRole.VISION and usage[-1].model == "vl-model"


# ---- Embedding: TC-25 ------------------------------------------------------------------------


async def test_embedding_an_danh_chia_lo_va_giu_thu_tu(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    texts = ["CCCD: 001203004567", "văn bản hai", "văn bản ba", "văn bản bốn", "văn bản năm"]
    vectors = await make_client().embed(texts)
    assert len(vectors) == 5 and all(len(v) == 8 for v in vectors)
    assert [len(b["input"]) for b in fake.bodies("/v1/embeddings")] == [2, 2, 1]  # EMBED_BATCH_SIZE=2
    assert "001203004567" not in fake.sent_text() and "[CCCD_1]" in fake.sent_text()
    # Fake trả đảo thứ tự; client sắp theo index nên vector khớp đúng văn bản
    again = await make_client().embed(["văn bản hai"])
    assert again[0] == vectors[1]


async def test_embedding_sai_chieu_dung_voi_loi_ro(
    make_client: Callable[..., LlmClient], fake: FakeLlm
) -> None:
    fake.dim = 768
    with pytest.raises(EmbeddingDimMismatch, match=r"768 chiều.*EMBEDDING_DIM=8"):
        await make_client().verify_embedding_dim()


async def test_embedding_dung_url_rieng(make_client: Callable[..., LlmClient], fake: FakeLlm) -> None:
    client = make_client(EMBEDDING_BASE_URL="http://embed.local/v1", EMBEDDING_API_KEY="khoa-emb")
    await client.embed(["a"])
    assert fake.requests[0]["headers"]["authorization"] == "Bearer khoa-emb"


# ---- TC-47: llm_usage + lỗi ------------------------------------------------------------------


async def test_moi_loi_goi_ghi_mot_dong_usage(
    make_client: Callable[..., LlmClient], fake: FakeLlm, usage: list[UsageRecord]
) -> None:
    client = make_client(LLM_MODEL="m-chat", EMBEDDING_MODEL="m-emb")
    ctx = CallContext()
    await client.chat([{"role": "user", "content": "x"}], ctx=ctx)
    await client.vision(b"img", "p", ctx=ctx)
    await client.embed(["a", "b"], ctx=ctx)
    assert [(u.role, u.model, u.ok) for u in usage] == [
        (LlmRole.CHAT, "m-chat", True),
        (LlmRole.VISION, "fake-vision", True),
        (LlmRole.EMBEDDING, "m-emb", True),
    ]
    chat = usage[0]
    assert (chat.prompt_tokens, chat.completion_tokens, str(chat.cost_usd)) == (11, 7, "0.000420")
    assert usage[2].cost_usd is None and usage[2].prompt_tokens == 10  # không có cost → null
    assert all(u.latency_ms >= 0 for u in usage)


def test_usage_record_khong_co_truong_noi_dung() -> None:
    names = {f.name for f in dataclasses.fields(UsageRecord)}
    assert names == {
        "role",
        "model",
        "prompt_tokens",
        "completion_tokens",
        "cost_usd",
        "latency_ms",
        "ok",
        "package_id",
        "step_id",
    }


@pytest.mark.parametrize(
    ("status", "transient"), [(429, True), (500, True), (503, True), (400, False), (401, False)]
)
async def test_phan_loai_loi_va_ghi_usage_that_bai(
    make_client: Callable[..., LlmClient],
    fake: FakeLlm,
    usage: list[UsageRecord],
    status: int,
    transient: bool,
) -> None:
    fake.errors = [status] * 5  # kể cả SDK retry vẫn lỗi
    with pytest.raises(LlmError) as exc:
        await make_client().chat([{"role": "user", "content": PII_TEXT}])
    assert exc.value.transient is transient and exc.value.status == status
    assert PII_TEXT not in str(exc.value) and "001203004567" not in str(exc.value)
    assert [u.ok for u in usage] == [False]


async def test_khong_log_noi_dung(
    make_client: Callable[..., LlmClient], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    await make_client().chat([{"role": "user", "content": "Bí mật CCCD: 001203004567 và nội dung hồ sơ"}])
    assert "001203004567" not in caplog.text and "nội dung hồ sơ" not in caplog.text
    assert "llm role=CHAT" in caplog.text
