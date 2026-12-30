"""TASK-001: định dạng lỗi chuẩn (docs/07) + GET /api/v1/health."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel, Field, field_validator

from app.api.v1.health import get_db_pinger
from app.core.config import Settings
from app.core.errors import ERROR_SPECS, AppError, ErrorCode
from app.main import create_app
from tests.conftest import DOCS


class _PackageIn(BaseModel):
    code: str = Field(max_length=5)
    name: str
    closing_date: str

    @field_validator("closing_date")
    @classmethod
    def _check(cls, v: str) -> str:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError("Ngày đóng thầu phải dạng YYYY-MM-DD")
        return v


def _build_app(settings: Settings, db_ok: bool = True) -> FastAPI:
    app = create_app(settings)

    async def _pinger() -> bool:
        return db_ok

    app.dependency_overrides[get_db_pinger] = lambda: _pinger

    @app.get("/api/v1/_test/app-error")
    async def _app_error() -> None:
        raise AppError(ErrorCode.INVALID_STATE, details={"guard": "HSMT_REQUIRED"})

    @app.get("/api/v1/_test/boom")
    async def _boom() -> None:
        so_cccd = "".join(str(d) for d in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 1))
        raise RuntimeError(f"CCCD {so_cccd} bị lộ")

    @app.post("/api/v1/_test/packages")
    async def _create(body: _PackageIn) -> dict[str, str]:
        return {"code": body.code}

    return app


@pytest.fixture
async def client(make_settings: Callable[..., Settings]) -> AsyncIterator[httpx.AsyncClient]:
    app = _build_app(make_settings())
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    # DOMAIN mặc định localhost → Origin hợp lệ cho POST (kiểm CSRF)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers={"Origin": "https://localhost"}
    ) as c:
        yield c


def _assert_error_shape(body: dict[str, object], code: str) -> None:
    assert set(body) == {"error"}
    err = body["error"]
    assert isinstance(err, dict)
    assert set(err) == {"code", "message", "details"}
    assert err["code"] == code
    assert isinstance(err["message"], str) and err["message"]


async def test_app_error(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/_test/app-error")
    assert r.status_code == 409
    body = r.json()
    _assert_error_shape(body, "INVALID_STATE")
    assert body["error"]["details"] == {"guard": "HSMT_REQUIRED"}
    assert body["error"]["message"] == "Thao tác không hợp lệ ở trạng thái hiện tại"


async def test_validation_error_tieng_viet(client: httpx.AsyncClient) -> None:
    payload = {"code": "QUA-DAI-123", "closing_date": "12/03/2025"}
    r = await client.post("/api/v1/_test/packages", json=payload)
    assert r.status_code == 400
    body = r.json()
    _assert_error_shape(body, "VALIDATION_ERROR")
    details = body["error"]["details"]
    assert details == {
        "code": ["Quá dài"],
        "name": ["Trường bắt buộc"],
        "closing_date": ["Ngày đóng thầu phải dạng YYYY-MM-DD"],
    }


async def test_json_hong(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/api/v1/_test/packages", content=b"{not json", headers={"content-type": "application/json"}
    )
    assert r.status_code == 400
    _assert_error_shape(r.json(), "VALIDATION_ERROR")


async def test_404_va_405(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/khong-ton-tai")
    assert r.status_code == 404
    _assert_error_shape(r.json(), "NOT_FOUND")
    r = await client.delete("/api/v1/health")
    assert r.status_code == 405
    _assert_error_shape(r.json(), "METHOD_NOT_ALLOWED")


async def test_loi_khong_xu_ly_khong_lo_noi_dung(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    r = await client.get("/api/v1/_test/boom")
    assert r.status_code == 500
    _assert_error_shape(r.json(), "INTERNAL_ERROR")
    assert "012345678901" not in r.text
    assert "012345678901" not in caplog.text


async def test_health_ok(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    # DB test dùng chung: test worker chạy trước trong vòng 60 s để lại heartbeat → "ok"
    assert r.json()["db"] == "ok" and r.json()["worker"] in ("unknown", "ok")


async def test_health_db_loi(make_settings: Callable[..., Settings]) -> None:
    app = _build_app(make_settings(), db_ok=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/v1/health")
    assert r.status_code == 503
    assert r.json() == {"db": "error", "worker": "unknown"}


def _docs07_error_table() -> dict[str, int]:
    text = (DOCS / "07-api-contracts.md").read_text(encoding="utf-8")
    section = text.split("## Bảng mã lỗi", 1)[1].split("## Endpoint", 1)[0]
    return {m[1]: int(m[0]) for m in re.findall(r"^\| (\d{3}) \| `([A-Z_]+)` \|", section, re.M)}


def test_ma_loi_khop_docs07() -> None:
    table = _docs07_error_table()
    assert set(table) == {c.value for c in ErrorCode}
    for code, http in table.items():
        assert ERROR_SPECS[ErrorCode(code)][0] == http, code


async def test_db_handler_dt001_thanh_409_con_loi_db_khac_500() -> None:
    from sqlalchemy.exc import DBAPIError

    from app.core.errors import _db_handler

    class _Orig(Exception):
        def __init__(self, sqlstate: str) -> None:
            self.sqlstate = sqlstate

    completed = DBAPIError("UPDATE", None, _Orig("DT001"))
    r = await _db_handler(None, completed)  # type: ignore[arg-type]
    assert r.status_code == 409
    assert b"PACKAGE_COMPLETED" in r.body and b"INVALID_STATE" in r.body
    other = DBAPIError("UPDATE", None, _Orig("23505"))
    assert (await _db_handler(None, other)).status_code == 500  # type: ignore[arg-type]
