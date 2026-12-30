"""/packages/{id}/bidders/{bid}/chat: hỏi đáp AI về nhà thầu, mỗi người một luồng (SCR-12, DEC-080)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.core.deps import CurrentUser, ScopedPackage, SessionDep, SettingsDep
from app.core.errors import AppError, ErrorCode
from app.core.llm_client import LlmClient, LlmError
from app.models import Bidder, ChatMessage
from app.schemas.chat import ChatIn, ChatMessageOut, ChatThread
from app.services import chat
from app.services.llm_usage import DbUsageRecorder
from app.services.pii_store import DbTokenStore

router = APIRouter(tags=["chat"])
PATH = "/packages/{package_id}/bidders/{bidder_id}/chat"


async def get_llm(request: Request, settings: SettingsDep) -> AsyncIterator[LlmClient]:
    """Client LLM cho một request (ẩn danh PII theo gói + ghi llm_usage). Test ghi đè dependency này."""
    sm = request.app.state.db.sessionmaker
    llm = LlmClient(
        settings,
        store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
        usage_recorder=DbUsageRecorder(sm),
    )
    try:
        yield llm
    finally:
        await llm.aclose()


LlmDep = Annotated[LlmClient, Depends(get_llm)]


async def _bidder(package: ScopedPackage, bidder_id: uuid.UUID, session: SessionDep) -> Bidder:
    bidder = await session.get(Bidder, bidder_id)
    if bidder is None or bidder.package_id != package.id:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy nhà thầu")
    return bidder


ScopedBidder = Annotated[Bidder, Depends(_bidder)]


def _out(m: ChatMessage) -> ChatMessageOut:
    return ChatMessageOut.model_validate(m, from_attributes=True)


@router.get(PATH, response_model=ChatThread)
async def get_thread(bidder: ScopedBidder, user: CurrentUser, session: SessionDep) -> ChatThread:
    return ChatThread(items=[_out(m) for m in await chat.thread(session, bidder.id, user.id)])


@router.post(PATH, response_model=ChatThread, status_code=status.HTTP_201_CREATED)
async def ask(
    body: ChatIn,
    bidder: ScopedBidder,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    llm: LlmDep,
) -> ChatThread:
    try:
        q, a = await chat.ask(
            session,
            llm,
            settings,
            package_id=bidder.package_id,
            bidder_id=bidder.id,
            user_id=user.id,
            question=body.question,
        )
    except LlmError:
        raise AppError(ErrorCode.SERVICE_UNAVAILABLE, "AI tạm thời không trả lời được, thử lại sau") from None
    return ChatThread(items=[_out(q), _out(a)])


@router.delete(PATH, status_code=status.HTTP_204_NO_CONTENT)
async def clear_thread(bidder: ScopedBidder, user: CurrentUser, session: SessionDep) -> Response:
    await chat.clear(session, bidder.id, user.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
