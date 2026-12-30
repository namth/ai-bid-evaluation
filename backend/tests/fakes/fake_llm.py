"""Server OpenAI-compatible giả (DEC-044): ghi lại mọi request, trả lời theo kịch bản.

Dùng với `httpx.ASGITransport` nên không mở cổng, không gọi mạng. Mặc định: chat trả "ok",
embedding trả vector `dim` chiều xác định theo nội dung.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

ChatReply = str | dict[str, Any] | Callable[[dict[str, Any]], str | dict[str, Any]]


@dataclass
class FakeLlm:
    dim: int = 1024
    usage: dict[str, Any] = field(
        default_factory=lambda: {"prompt_tokens": 11, "completion_tokens": 7, "cost": 0.00042}
    )
    requests: list[dict[str, Any]] = field(default_factory=list)  # {"path", "body", "headers"}
    chat_script: list[ChatReply] = field(default_factory=list)
    errors: list[int] = field(default_factory=list)  # mã HTTP lỗi trả lần lượt trước khi trả lời thường
    default_reply: str = "ok"

    # ---- tiện ích cho test ----
    def bodies(self, path: str = "/v1/chat/completions") -> list[dict[str, Any]]:
        return [r["body"] for r in self.requests if r["path"] == path]

    def sent_text(self) -> str:
        """Toàn bộ nội dung request đã gửi tới server giả (để kiểm không lọt PII)."""
        return json.dumps([r["body"] for r in self.requests], ensure_ascii=False)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app()), base_url="http://fake-llm.local"
        )

    # ---- ASGI ----
    def app(self) -> Starlette:
        return Starlette(
            routes=[
                Route("/v1/chat/completions", self._chat, methods=["POST"]),
                Route("/v1/embeddings", self._embeddings, methods=["POST"]),
            ]
        )

    async def _record(self, request: Request) -> dict[str, Any]:
        body: dict[str, Any] = await request.json()
        self.requests.append({"path": request.url.path, "body": body, "headers": dict(request.headers)})
        return body

    def _fail(self) -> JSONResponse | None:
        if self.errors:
            code = self.errors.pop(0)
            return JSONResponse({"error": {"message": "boom", "type": "fake"}}, status_code=code)
        return None

    async def _chat(self, request: Request) -> JSONResponse:
        body = await self._record(request)
        if (failure := self._fail()) is not None:
            return failure
        reply = self.chat_script.pop(0) if self.chat_script else self.default_reply
        if callable(reply):
            reply = reply(body)
        message: dict[str, Any] = {"role": "assistant", "content": reply} if isinstance(reply, str) else reply
        return JSONResponse(
            {
                "id": "chatcmpl-fake",
                "object": "chat.completion",
                "created": 0,
                "model": body.get("model", ""),
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
                    }
                ],
                "usage": self.usage,
            }
        )

    async def _embeddings(self, request: Request) -> JSONResponse:
        body = await self._record(request)
        if (failure := self._fail()) is not None:
            return failure
        inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
        data = []
        for i, text in enumerate(inputs):
            digest = hashlib.sha256(str(text).encode()).digest()
            vec = [digest[j % len(digest)] / 255 for j in range(self.dim)]
            data.append({"object": "embedding", "index": i, "embedding": vec})
        # trả đảo thứ tự để kiểm client sắp theo `index`
        data.reverse()
        return JSONResponse(
            {
                "object": "list",
                "data": data,
                "model": body.get("model", ""),
                "usage": {"prompt_tokens": 5 * len(inputs), "total_tokens": 5 * len(inputs)},
            }
        )


def tool_call_message(name: str, arguments: dict[str, Any], call_id: str = "call_1") -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
            }
        ],
    }
