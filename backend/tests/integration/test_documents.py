"""TASK-009: tải tài liệu an toàn (TC-27), phạm vi (TC-08 phần pdf), Range, trang."""

from __future__ import annotations

import io
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.models import Page
from app.models.enums import TextSource, UserRole
from tests.integration.conftest import SeedUser, UserFactory, api_settings, login_as
from tests.integration.helpers import PACKAGES, add_bidder, create_package

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n" + b"x" * 3000
PDF_ENCRYPTED = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<</Encrypt 2 0 R>>\n%%EOF\n"


def _ooxml(folder: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(f"{folder}/document.xml", "<x/>")
    return buf.getvalue()


@pytest.fixture
async def upload_dir(api_app: FastAPI, tmp_path: Path) -> Path:
    api_app.state.settings = api_settings(UPLOAD_DIR=str(tmp_path / "uploads"))
    return tmp_path / "uploads"


@pytest.fixture
async def world(
    client: httpx.AsyncClient, make_user: UserFactory, upload_dir: Path
) -> dict[str, SeedUser | str]:
    owner, outsider = await make_user(UserRole.CHUYEN_VIEN), await make_user(UserRole.CHUYEN_VIEN)
    leader = await make_user(UserRole.LANH_DAO)
    await login_as(client, owner)
    pkg = await create_package(client)
    bidder = await add_bidder(client, pkg["id"])
    return {
        "owner": owner,
        "outsider": outsider,
        "leader": leader,
        "pid": str(pkg["id"]),
        "bid": str(bidder["id"]),
    }


def _url(w: dict[str, SeedUser | str]) -> str:
    return f"{PACKAGES}/{w['pid']}/documents"


async def _up(
    client: httpx.AsyncClient,
    w: dict[str, SeedUser | str],
    data: bytes = PDF,
    name: str = "ho-so.pdf",
    kind: str = "HSMT",
    **form: str,
) -> httpx.Response:
    return await client.post(_url(w), data={"kind": kind, **form}, files={"file": (name, data)})


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


async def test_tai_pdf_hop_le_luu_ngoai_goc_tren_dia(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], upload_dir: Path
) -> None:
    r = await _up(client, world)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "HSMT" and body["status"] == "UPLOADED" and body["size_bytes"] == len(PDF)
    assert len(body["sha256"]) == 64
    assert "original_path" not in body
    [f] = _files(upload_dir)
    assert f.read_bytes() == PDF
    assert f.relative_to(upload_dir).parts[0] == world["pid"]


async def test_tai_docx_xlsx_ehsdt_can_bidder(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str]
) -> None:
    r = await _up(client, world, _ooxml("word"), "a.docx", "EHSDT", bidder_id=str(world["bid"]))
    assert r.status_code == 201, r.text
    r = await _up(client, world, _ooxml("xl"), "b.xlsx", "EHSDT", bidder_id=str(world["bid"]))
    assert r.status_code == 201, r.text
    r = await _up(client, world, PDF, "c.pdf", "EHSDT")
    assert r.status_code == 400 and "bidder_id" in r.json()["error"]["details"]
    r = await _up(client, world, PDF, "c.pdf", "EHSDT", bidder_id=str(uuid.uuid4()))
    assert r.status_code == 400
    r = await _up(client, world, PDF, "c.pdf", "HSMT", bidder_id=str(world["bid"]))
    assert r.status_code == 400
    r = await _up(client, world, PDF, "c.pdf", "KB")
    assert r.status_code == 400


async def test_exe_doi_duoi_pdf_415_va_khong_de_lai_file(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], upload_dir: Path
) -> None:
    r = await _up(client, world, b"MZ\x90\x00" + b"\x00" * 500, "virus.pdf")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert _files(upload_dir) == []


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (PDF, "x.txt"),
        (PDF, "khong-duoi"),
        (PDF, "x.docx"),  # nội dung PDF, đuôi docx
        (_ooxml("word"), "x.pdf"),
        (_ooxml("word"), "x.xlsx"),
        (_ooxml("ppt"), "x.docx"),
        (b"PK\x03\x04rac", "x.docx"),
        (b"", "x.pdf"),
    ],
)
async def test_dinh_dang_sai_415(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], data: bytes, name: str
) -> None:
    assert (await _up(client, world, data, name)).status_code == 415


async def test_pdf_mat_khau_415(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], upload_dir: Path
) -> None:
    r = await _up(client, world, PDF_ENCRYPTED)
    assert r.status_code == 415
    assert "mật khẩu" in r.json()["error"]["message"]
    assert _files(upload_dir) == []


async def test_ten_file_duong_dan_khong_thoat_thu_muc(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], upload_dir: Path
) -> None:
    r = await _up(client, world, PDF, "../../x.pdf")
    assert r.status_code == 201
    assert r.json()["original_name"] == "x.pdf"
    [f] = _files(upload_dir)
    assert f.relative_to(upload_dir).parts[0] == world["pid"]
    assert ".." not in f.relative_to(upload_dir).parts


async def test_vuot_dung_luong_413_khi_ghi_luong(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], api_app: FastAPI, upload_dir: Path
) -> None:
    api_app.state.settings = api_settings(UPLOAD_DIR=str(upload_dir), MAX_UPLOAD_MB=1)
    r = await _up(client, world, PDF + b"y" * (1024 * 1024))
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert _files(upload_dir) == []


async def test_content_length_qua_lon_413_truoc_khi_doc_body(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str]
) -> None:
    r = await client.post(
        _url(world),
        content=b"x",
        headers={"Content-Length": str(201 * 1024 * 1024 + 2 * 1024 * 1024), "Content-Type": "text/plain"},
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "FILE_TOO_LARGE"


async def test_het_dung_luong_dia_507(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], api_app: FastAPI, upload_dir: Path
) -> None:
    api_app.state.settings = api_settings(UPLOAD_DIR=str(upload_dir), DISK_MIN_FREE_GB=10**7)
    r = await _up(client, world)
    assert r.status_code == 507
    assert r.json()["error"]["code"] == "DISK_FULL"


async def test_phan_quyen_upload(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], upload_dir: Path
) -> None:
    await login_as(client, world["outsider"])  # type: ignore[arg-type]
    assert (await _up(client, world)).status_code == 404
    await login_as(client, world["leader"])  # type: ignore[arg-type]
    assert (await _up(client, world)).status_code == 403
    assert _files(upload_dir) == []


async def test_chi_upload_khi_draft(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], api_app: FastAPI
) -> None:
    from sqlalchemy import update

    from app.models import Package
    from app.models.enums import PackageStatus

    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(Package)
            .where(Package.id == uuid.UUID(str(world["pid"])))
            .values(status=PackageStatus.PROCESSING)
        )
        await s.commit()
    r = await _up(client, world)
    assert r.status_code == 409
    assert r.json()["error"]["details"] == {"guard": "PACKAGE_NOT_DRAFT"}


async def test_gioi_han_30_lan_moi_gio(client: httpx.AsyncClient, world: dict[str, SeedUser | str]) -> None:
    for _ in range(30):
        assert (await _up(client, world)).status_code == 201
    r = await _up(client, world)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"


async def test_liet_ke_xoa_va_audit(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], upload_dir: Path
) -> None:
    doc = (await _up(client, world)).json()
    r = await client.get(_url(world))
    assert [d["id"] for d in r.json()["items"]] == [doc["id"]]
    assert (await client.delete(f"/api/v1/documents/{doc['id']}")).status_code == 204
    assert _files(upload_dir) == []
    assert (await client.get(_url(world))).json()["items"] == []
    assert (await client.delete(f"/api/v1/documents/{doc['id']}")).status_code == 404


async def test_pdf_stream_va_range(client: httpx.AsyncClient, world: dict[str, SeedUser | str]) -> None:
    doc = (await _up(client, world)).json()
    url = f"/api/v1/documents/{doc['id']}/pdf"
    r = await client.get(url)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    r = await client.get(url, headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.content == PDF[:10]
    assert r.headers["content-range"] == f"bytes 0-9/{len(PDF)}"


async def test_pdf_phan_quyen_tc08(client: httpx.AsyncClient, world: dict[str, SeedUser | str]) -> None:
    doc = (await _up(client, world)).json()
    url = f"/api/v1/documents/{doc['id']}/pdf"
    await login_as(client, world["outsider"])  # type: ignore[arg-type]
    assert (await client.get(url)).status_code == 404
    assert (await client.get(f"/api/v1/documents/{doc['id']}/pages/1")).status_code == 404
    assert (await client.delete(f"/api/v1/documents/{doc['id']}")).status_code == 404
    await login_as(client, world["leader"])  # type: ignore[arg-type]
    assert (await client.get(url)).status_code == 200
    assert (await client.delete(f"/api/v1/documents/{doc['id']}")).status_code == 403
    await login_as(client, world["owner"])  # type: ignore[arg-type]
    assert (await client.get(f"/api/v1/documents/{uuid.uuid4()}/pdf")).status_code == 404


async def test_docx_chua_co_pdf_404(client: httpx.AsyncClient, world: dict[str, SeedUser | str]) -> None:
    doc = (await _up(client, world, _ooxml("word"), "a.docx")).json()
    assert (await client.get(f"/api/v1/documents/{doc['id']}/pdf")).status_code == 404


async def test_doc_trang(
    client: httpx.AsyncClient, world: dict[str, SeedUser | str], api_app: FastAPI
) -> None:
    doc = (await _up(client, world)).json()
    async with api_app.state.db.sessionmaker() as s:
        s.add(
            Page(
                document_id=uuid.UUID(doc["id"]),
                page_number=2,
                text="Nội dung",
                text_source=TextSource.OCR,
                is_scanned=True,
            )
        )
        await s.commit()
    r = await client.get(f"/api/v1/documents/{doc['id']}/pages/2")
    assert r.status_code == 200
    assert r.json() == {"page_number": 2, "text": "Nội dung", "text_source": "OCR", "is_scanned": True}
    assert (await client.get(f"/api/v1/documents/{doc['id']}/pages/3")).status_code == 404
