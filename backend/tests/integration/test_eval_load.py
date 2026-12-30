"""TASK-029: `eval.load_db.load_items` đọc kết quả gói thành Item (citation theo field_path)."""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.models import Bidder, Citation, CriteriaSet, Criterion, Evaluation
from app.models.enums import AiResult, CriteriaForm, CriterionKind, DocumentKind
from eval.load_db import load_items
from tests.integration.conftest import UserFactory, login_as
from tests.integration.helpers import add_document, create_package


async def test_load_items_gan_citation_theo_truong(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    async with api_app.state.db.sessionmaker() as s:
        cset = CriteriaSet(name="Bộ", is_template=False, package_id=pid)
        b = Bidder(package_id=pid, name="NT giả")
        s.add_all([cset, b])
        await s.flush()
        c1 = Criterion(
            set_id=cset.id, form=CriteriaForm.MAU_01, code="1.1", title="t", kind=CriterionKind.QUALITATIVE
        )
        c2 = Criterion(
            set_id=cset.id, form=CriteriaForm.MAU_02, code="2.1", title="t", kind=CriterionKind.QUALITATIVE
        )
        s.add_all([c1, c2])
        await s.flush()
        bid = b.id
        e1 = Evaluation(
            bidder_id=b.id,
            criterion_id=c1.id,
            ai_result=AiResult.DAT,
            extracted_fields={
                "gia": {"value": "100"},
                "ngay": {"value": "01/01/2026"},
                "rong": {"value": None},
            },
            model_name="fake-model",
        )
        e2 = Evaluation(bidder_id=b.id, criterion_id=c2.id)
        s.add_all([e1, e2])
        await s.commit()
        e1_id = e1.id
    doc = await add_document(api_app, pid, DocumentKind.EHSDT, bid)
    async with api_app.state.db.sessionmaker() as s:
        common = {"evaluation_id": e1_id, "document_id": doc, "file_name": "f.pdf", "page_number": 1}
        s.add(Citation(**common, exact_quote="100", quote_verified=True, field_path="gia"))
        s.add(Citation(**common, exact_quote="x", quote_verified=False, field_path="ngay"))
        await s.commit()

    async with api_app.state.db.sessionmaker() as s:
        items, names, model = await load_items(s, pid)
        with pytest.raises(ValueError):
            await load_items(s, uuid.uuid4())
    assert names == ["NT giả"] and model == "fake-model"
    by_code = {it.code: it for it in items}
    one = by_code["1.1"]
    assert one.form == "MAU_01" and one.ai_result == "DAT"
    assert sorted(one.citations_verified) == [False, True]
    assert one.fields["gia"].verified is True and one.fields["ngay"].verified is False
    assert "rong" not in one.fields
    assert by_code["2.1"].ai_result == "PENDING" and by_code["2.1"].fields == {}
