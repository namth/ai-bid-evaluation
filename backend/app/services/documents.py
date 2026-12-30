"""Lưu tài liệu tải lên an toàn (docs/10 — Upload, TC-27, INV-6).

- Ghi theo luồng vào file tạm (không nạp cả file vào RAM), đếm byte, tính sha256, chặn quá giới hạn.
- Kiểm magic bytes (không tin đuôi/Content-Type) và khớp đuôi: pdf/docx/xlsx.
- PDF có mật khẩu (`/Encrypt`) → từ chối; docx/xlsx phải là zip OOXML đúng loại.
- Tên file lưu trên đĩa do hệ thống sinh; tên gốc chỉ nằm trong DB (đã làm sạch).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import anyio

from app.core.errors import AppError, ErrorCode

CHUNK = 1024 * 1024
ZIP_MAX_ENTRIES = 20000  # chặn zip có số mục bất thường khi đọc danh sách


class FileType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"


class AsyncReader(Protocol):
    async def read(self, size: int = -1, /) -> bytes: ...


@dataclass(frozen=True)
class StoredFile:
    relative_path: str  # so với UPLOAD_DIR, dạng `<package_id>/<uuid>.<ext>`
    file_type: FileType
    size_bytes: int
    sha256: str
    original_name: str


def clean_name(raw: str | None) -> str:
    """Tên hiển thị: bỏ thư mục (`../../x` → `x`), ký tự điều khiển, giới hạn 500 ký tự."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return (name or "tai-lieu")[:500]


def _unsupported(message: str) -> AppError:
    return AppError(ErrorCode.UNSUPPORTED_FILE, message)


def _extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _pdf_is_encrypted(path: Path) -> bool:
    """Tìm `/Encrypt` theo từng khối (có phần chồng), không đọc cả file vào RAM."""
    needle, tail = b"/Encrypt", b""
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            if needle in tail + chunk:
                return True
            tail = chunk[-(len(needle) - 1) :]
    return False


def _detect(path: Path, ext: str) -> FileType:
    with path.open("rb") as f:
        head = f.read(8)
    if head.startswith(b"%PDF-"):
        if ext != "pdf":
            raise _unsupported("Nội dung là PDF nhưng đuôi tệp không phải .pdf")
        if _pdf_is_encrypted(path):
            raise _unsupported("PDF có mật khẩu hoặc bị mã hoá — hãy gỡ mật khẩu rồi tải lại")
        return FileType.PDF
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
        except (zipfile.BadZipFile, OSError) as e:
            raise _unsupported("Tệp Office bị hỏng") from e
        if len(names) > ZIP_MAX_ENTRIES:
            raise _unsupported("Tệp Office có cấu trúc bất thường")
        if "[Content_Types].xml" in names and any(n.startswith("word/") for n in names):
            kind = FileType.DOCX
        elif "[Content_Types].xml" in names and any(n.startswith("xl/") for n in names):
            kind = FileType.XLSX
        else:
            raise _unsupported("Chỉ nhận tệp PDF, DOCX, XLSX")
        if ext != kind.value:
            raise _unsupported(f"Nội dung là {kind.value.upper()} nhưng đuôi tệp không khớp")
        return kind
    raise _unsupported("Chỉ nhận tệp PDF, DOCX, XLSX")


def ensure_disk_space(root: Path, min_free_gb: int, need_bytes: int = 0) -> None:
    root.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(root).free
    if free - need_bytes < min_free_gb * 1024**3:
        raise AppError(ErrorCode.DISK_FULL)


def resolve(upload_dir: str, relative_path: str) -> Path:
    """Đường dẫn tuyệt đối của file đã lưu; từ chối nếu thoát khỏi `UPLOAD_DIR`."""
    root = Path(upload_dir).resolve()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise AppError(ErrorCode.NOT_FOUND)
    return path


KB_DIR = "kb"  # tài liệu kho tri thức không thuộc gói (DEC-074)


async def store_upload(
    source: AsyncReader,
    *,
    original_name: str | None,
    package_id: uuid.UUID | None,
    upload_dir: str,
    max_bytes: int,
    min_free_gb: int,
) -> StoredFile:
    """Ghi, kiểm và đặt file vào `<UPLOAD_DIR>/<package_id|kb>/<uuid>.<ext>`. Lỗi → không để lại file."""
    root = Path(upload_dir)
    ensure_disk_space(root, min_free_gb)
    name = clean_name(original_name)
    ext = _extension(name)
    if ext not in {t.value for t in FileType}:
        raise _unsupported("Chỉ nhận tệp PDF, DOCX, XLSX")

    tmp_dir = root / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / uuid.uuid4().hex
    digest, size = hashlib.sha256(), 0
    try:
        async with await anyio.open_file(tmp, "wb") as out:
            while chunk := await source.read(CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise AppError(ErrorCode.FILE_TOO_LARGE, details={"max_mb": max_bytes // 1048576})
                digest.update(chunk)
                await out.write(chunk)
        if size == 0:
            raise _unsupported("Tệp rỗng")
        file_type = await anyio.to_thread.run_sync(_detect, tmp, ext)
        ensure_disk_space(root, min_free_gb)
        rel = f"{package_id or KB_DIR}/{uuid.uuid4().hex}.{file_type.value}"
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
        return StoredFile(rel, file_type, size, digest.hexdigest(), name)
    finally:
        tmp.unlink(missing_ok=True)


def remove_file(upload_dir: str, relative_path: str | None) -> None:
    if relative_path:
        resolve(upload_dir, relative_path).unlink(missing_ok=True)
