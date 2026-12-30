"""Cửa duy nhất gọi LLM (INV-7, DEC-002, BR-20): chat, structured output, vision, embedding.

- Chỉ module này import `openai`; nhà cung cấp/model hoàn toàn do `Settings` (DEC-003).
- Mọi text chat/embedding đi qua `services.pii.anonymize` (khi `PII_REDACTION`), output được hoàn nguyên.
  Ảnh gửi Vision không che được (rủi ro đã chấp nhận, DEC-057).
- Mỗi lời gọi ghi `llm_usage` (DEC-059). Không log nội dung prompt/response hay đưa nó vào thông báo lỗi.
- Retry tạm thời ở mức bước pipeline (DEC-039); ở đây SDK chỉ thử lại nhẹ cho 429/5xx.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Generic, TypeVar

import httpx
import openai
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.models.enums import LlmRole
from app.services import pii
from app.services.llm_usage import UsageRecord

logger = logging.getLogger(__name__)

# SDK openai ghi toàn bộ body request ở mức DEBUG và httpx ghi URL ở INFO: tắt để không lộ nội dung hồ sơ
for _name in ("openai", "httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")

SCHEMA_INVALID = "SCHEMA_INVALID"
MAX_REASKS = 2  # docs/08: output sai schema → hỏi lại tối đa 2 lần
SDK_MAX_RETRIES = 2

UsageRecorder = Callable[[UsageRecord], Awaitable[None]]
StoreFactory = Callable[[uuid.UUID | None], pii.TokenStore]
Message = dict[str, Any]


class LlmError(Exception):
    """Lỗi gọi LLM. `transient` = nên retry ở mức bước (timeout, 429, 5xx, mất kết nối)."""

    def __init__(self, message: str, *, transient: bool = False, status: int | None = None) -> None:
        super().__init__(message)
        self.transient = transient
        self.status = status


class LlmSchemaError(LlmError):
    """Output không hợp schema sau `MAX_REASKS` lần hỏi lại → Agent đặt `CAN_LAM_RO` + `SCHEMA_INVALID`."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("Output LLM không hợp schema")
        self.reasons = reasons


class EmbeddingDimMismatch(LlmError):
    def __init__(self, expected: int, got: int) -> None:
        super().__init__(f"Embedding trả {got} chiều, cấu hình EMBEDDING_DIM={expected}")
        self.expected, self.got = expected, got


@dataclass(frozen=True)
class CallContext:
    """Ngữ cảnh gọi: gói (token PII ổn định theo gói) và bước pipeline (ghi chi phí)."""

    package_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ToolCallOut:
    id: str
    name: str
    arguments: str  # JSON, đã hoàn nguyên PII


@dataclass(frozen=True)
class ChatOutput:
    content: str | None
    tool_calls: list[ToolCallOut]
    finish_reason: str | None
    uncertain: list[str] = field(default_factory=list)  # vd LLM_UNCERTAIN (BR-20)


@dataclass(frozen=True)
class StructuredOutput(Generic[T]):
    value: T
    uncertain: list[str]


def _classify(e: Exception) -> LlmError:
    # Không đưa str(e) vào thông báo: có thể chứa nội dung prompt/response
    if isinstance(e, openai.APITimeoutError):
        return LlmError("LLM timeout", transient=True)
    if isinstance(e, openai.APIConnectionError):
        return LlmError("Không kết nối được LLM", transient=True)
    if isinstance(e, openai.APIStatusError):
        status = e.status_code
        return LlmError(f"LLM trả lỗi HTTP {status}", transient=status == 429 or status >= 500, status=status)
    return LlmError(f"Lỗi LLM: {type(e).__name__}")


def _cost(usage: Any) -> Decimal | None:
    """Chi phí từ `usage.cost` của OpenRouter nếu có (docs/08); không có → None."""
    raw = getattr(usage, "cost", None)
    if raw is None and getattr(usage, "model_extra", None):
        raw = usage.model_extra.get("cost")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw)).quantize(Decimal("0.000001"))
    except ArithmeticError:
        return None


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _strip_fence(text: str) -> str:
    m = _FENCE_RE.match(text)
    return m.group(1) if m else text.strip()


def _error_summary(e: ValidationError) -> str:
    """Tóm tắt lỗi cho lần hỏi lại: vị trí + loại lỗi, không lặp lại giá trị đầu vào."""
    return "; ".join(
        f"{'.'.join(str(p) for p in err['loc']) or '_'}: {err['msg']}"
        for err in e.errors(include_input=False)
    )


class LlmClient:
    def __init__(
        self,
        settings: Settings,
        *,
        store_factory: StoreFactory | None = None,
        usage_recorder: UsageRecorder | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._s = settings
        self._store_factory = store_factory
        self._record = usage_recorder
        self._chat = AsyncOpenAI(
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
            timeout=settings.LLM_TIMEOUT_S,
            max_retries=SDK_MAX_RETRIES,
            http_client=http_client,
        )
        self._embed = AsyncOpenAI(
            base_url=settings.embedding_base_url,
            api_key=settings.embedding_api_key,
            timeout=settings.LLM_TIMEOUT_S,
            max_retries=SDK_MAX_RETRIES,
            http_client=http_client,
        )

    async def aclose(self) -> None:
        await self._chat.close()
        await self._embed.close()

    # ---- PII ----------------------------------------------------------------------------------

    def _store(self, ctx: CallContext) -> pii.TokenStore | None:
        if not self._s.PII_REDACTION:
            return None
        if self._store_factory is not None and ctx.package_id is not None:
            return self._store_factory(ctx.package_id)
        return pii.InMemoryTokenStore()  # lời gọi ngoài gói (KB): ánh xạ chỉ sống trong lời gọi

    async def anonymize(self, text: str, ctx: CallContext) -> str:
        store = self._store(ctx)
        return text if store is None else await pii.anonymize(text, store)

    async def restore(self, text: str, ctx: CallContext) -> pii.Restored:
        store = self._store(ctx)
        return pii.Restored(text, ()) if store is None else await pii.restore(text, store)

    async def _anonymize_messages(
        self, messages: Sequence[Message], store: pii.TokenStore | None
    ) -> list[Message]:
        if store is None:
            return [dict(m) for m in messages]
        out: list[Message] = []
        for m in messages:
            m = dict(m)
            content = m.get("content")
            if isinstance(content, str):
                m["content"] = await pii.anonymize(content, store)
            elif isinstance(content, list):
                parts = []
                for p in content:
                    if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str):
                        p = {**p, "text": await pii.anonymize(p["text"], store)}
                    parts.append(p)
                m["content"] = parts
            if m.get("tool_calls"):
                calls = []
                for c in m["tool_calls"]:
                    fn = dict(c.get("function", {}))
                    if isinstance(fn.get("arguments"), str):
                        fn["arguments"] = await pii.anonymize(fn["arguments"], store)
                    calls.append({**c, "function": fn})
                m["tool_calls"] = calls
            out.append(m)
        return out

    # ---- Gọi + ghi chi phí --------------------------------------------------------------------

    async def _call(self, role: LlmRole, model: str, ctx: CallContext, make: Callable[[], Awaitable[R]]) -> R:
        start = time.perf_counter()
        ok, prompt_t, completion_t, cost = False, 0, 0, None
        try:
            resp = await make()
            usage = getattr(resp, "usage", None)
            if usage is not None:
                prompt_t = int(getattr(usage, "prompt_tokens", 0) or 0)
                completion_t = int(getattr(usage, "completion_tokens", 0) or 0)
                cost = _cost(usage)
            ok = True
            return resp
        except LlmError:
            raise
        except Exception as e:
            raise _classify(e) from None
        finally:
            ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "llm role=%s model=%s tokens=%d/%d ms=%d ok=%s",
                role.value,
                model,
                prompt_t,
                completion_t,
                ms,
                ok,
            )
            if self._record is not None:
                await self._record(
                    UsageRecord(
                        role, model, prompt_t, completion_t, cost, ms, ok, ctx.package_id, ctx.step_id
                    )
                )

    # ---- Chat ---------------------------------------------------------------------------------

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        ctx: CallContext | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        restore: bool = True,
    ) -> ChatOutput:
        ctx = ctx or CallContext()
        store = self._store(ctx)
        sent = await self._anonymize_messages(messages, store)
        kwargs: dict[str, Any] = {"model": self._s.LLM_MODEL, "messages": sent, "temperature": temperature}
        if tools:
            kwargs["tools"] = list(tools)
        if response_format:
            kwargs["response_format"] = response_format
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if self._s.LLM_EXTRA_BODY_JSON:
            kwargs["extra_body"] = self._s.LLM_EXTRA_BODY_JSON
        resp = await self._call(
            LlmRole.CHAT, self._s.LLM_MODEL, ctx, lambda: self._chat.chat.completions.create(**kwargs)
        )
        if not resp.choices:
            raise LlmError("LLM không trả lựa chọn nào", transient=True)
        choice = resp.choices[0]
        content = choice.message.content
        calls = [
            ToolCallOut(c.id, c.function.name, c.function.arguments)
            for c in (choice.message.tool_calls or [])
            if c.type == "function"
        ]
        unknown: list[str] = []
        if restore and store is not None:
            if content:
                r = await pii.restore(content, store)
                content, unknown = r.text, [*unknown, *r.unknown_tokens]
            restored_calls = []
            for c in calls:
                r = await pii.restore(c.arguments, store)
                unknown += list(r.unknown_tokens)
                restored_calls.append(ToolCallOut(c.id, c.name, r.text))
            calls = restored_calls
        return ChatOutput(content, calls, choice.finish_reason, [pii.LLM_UNCERTAIN] if unknown else [])

    async def chat_structured(
        self,
        messages: Sequence[Message],
        response_model: type[T],
        *,
        ctx: CallContext | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        restore: bool = True,
    ) -> StructuredOutput[T]:
        """Ép output vào `response_model`; sai schema → hỏi lại tối đa `MAX_REASKS` lần."""
        ctx = ctx or CallContext()
        schema = response_model.model_json_schema()
        fmt = {
            "type": "json_schema",
            "json_schema": {"name": response_model.__name__, "schema": schema, "strict": False},
        }
        convo: list[Message] = [
            *messages,
            {
                "role": "system",
                "content": "Chỉ trả về MỘT đối tượng JSON hợp lệ theo JSON Schema sau, không giải thích:\n"
                + json.dumps(schema, ensure_ascii=False),
            },
        ]
        reasons: list[str] = []
        for attempt in range(MAX_REASKS + 1):
            out = await self.chat(
                convo,
                ctx=ctx,
                response_format=fmt,
                temperature=temperature,
                max_tokens=max_tokens,
                restore=restore,
            )
            raw = _strip_fence(out.content or "")
            try:
                return StructuredOutput(response_model.model_validate_json(raw), out.uncertain)
            except ValidationError as e:
                reasons.append(_error_summary(e))
                if attempt == MAX_REASKS:
                    break
                # Hội thoại giữ bản đã ẩn danh: gửi lại đúng text model vừa trả (qua anonymize ở chat())
                convo += [
                    {"role": "assistant", "content": out.content or ""},
                    {
                        "role": "user",
                        "content": "Output chưa hợp schema ("
                        + reasons[-1][:1000]
                        + "). Hãy trả lại JSON đúng schema.",
                    },
                ]
        raise LlmSchemaError(reasons)

    # ---- Vision -------------------------------------------------------------------------------

    async def vision(
        self, image: bytes, prompt: str, *, ctx: CallContext | None = None, mime: str = "image/png"
    ) -> str:
        """OCR/đọc ảnh trang. Ảnh không ẩn danh được (DEC-057); `prompt` là chỉ dẫn của hệ thống."""
        ctx = ctx or CallContext()
        data_url = f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"
        messages: list[Message] = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ]
        kwargs: dict[str, Any] = {"model": self._s.VISION_MODEL, "messages": messages, "temperature": 0.0}
        if self._s.LLM_EXTRA_BODY_JSON:
            kwargs["extra_body"] = self._s.LLM_EXTRA_BODY_JSON
        resp = await self._call(
            LlmRole.VISION, self._s.VISION_MODEL, ctx, lambda: self._chat.chat.completions.create(**kwargs)
        )
        return (resp.choices[0].message.content or "") if resp.choices else ""

    # ---- Embedding ----------------------------------------------------------------------------

    async def embed(self, texts: Sequence[str], *, ctx: CallContext | None = None) -> list[list[float]]:
        """Vector theo thứ tự `texts`, text đã ẩn danh (BR-20). Sai chiều → `EmbeddingDimMismatch`."""
        ctx = ctx or CallContext()
        store = self._store(ctx)
        sent = [t if store is None else await pii.anonymize(t, store) for t in texts]
        vectors: list[list[float]] = []
        step = self._s.EMBED_BATCH_SIZE
        for i in range(0, len(sent), step):
            batch = sent[i : i + step]
            resp = await self._call(
                LlmRole.EMBEDDING,
                self._s.EMBEDDING_MODEL,
                ctx,
                lambda b=batch: self._embed.embeddings.create(model=self._s.EMBEDDING_MODEL, input=b),  # type: ignore[misc]
            )
            data = sorted(resp.data, key=lambda d: d.index)
            if len(data) != len(batch):
                raise LlmError("Số vector embedding không khớp số văn bản", transient=True)
            for d in data:
                if len(d.embedding) != self._s.EMBEDDING_DIM:
                    raise EmbeddingDimMismatch(self._s.EMBEDDING_DIM, len(d.embedding))
                vectors.append(list(d.embedding))
        return vectors

    async def verify_embedding_dim(self) -> None:
        """Worker gọi khi khởi động (TC-25): chiều vector thật phải bằng `EMBEDDING_DIM`."""
        await self.embed(["kiểm tra chiều embedding"])
