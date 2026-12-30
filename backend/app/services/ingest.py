"""Đọc tài liệu cuốn chiếu (INV-6, BR-08; docs/05 "Pipeline cuốn chiếu").

Hàm đồng bộ ở đây chạy trong `asyncio.to_thread`. Không bao giờ giữ danh sách toàn bộ trang:
mỗi lần chỉ mở một tài liệu, đọc một cụm trang `PDF_BATCH_PAGES`, đóng ngay.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from app.core.config import Settings
from app.services.documents import KB_DIR, resolve
from app.services.pipeline import StepError

SCAN_TEXT_MIN_CHARS = 20  # docs/05: < 20 ký tự và trang có ảnh → trang scan
CHUNK_MAX_CHARS = 1500  # BR-13/docs/12: cắt theo câu khi vượt, chồng 150 ký tự
CHUNK_OVERLAP = 150
MAX_TABLE_ROWS = 500  # chặn bảng bất thường làm phình JSONB


@dataclass(frozen=True)
class PageData:
    number: int
    text: str
    is_scanned: bool
    tables: list[list[list[str | None]]] | None


def plan_batches(page_count: int, size: int) -> list[tuple[int, int]]:
    """Cụm trang 1-based, bao gồm hai đầu: (1,8), (9,16)…"""
    return [(a, min(a + size - 1, page_count)) for a in range(1, page_count + 1, size)]


def batch_key(document_id: uuid.UUID, start: int, end: int) -> str:
    return f"{document_id}:p{start}-{end}"


def parse_batch_key(key: str) -> tuple[int, int]:
    m = re.fullmatch(r".+:p(\d+)-(\d+)", key)
    if m is None:
        raise StepError(f"step_key không hợp lệ: {key[:60]}")
    return int(m.group(1)), int(m.group(2))


def page_key(document_id: uuid.UUID, number: int) -> str:
    return f"{document_id}:p{number}"


def batch_start_of(page_number: int, size: int) -> int:
    return ((page_number - 1) // size) * size + 1


# ---- Chuyển đổi -----------------------------------------------------------------------------------


async def run_soffice(src: Path, outdir: Path, timeout_s: int) -> Path:
    """LibreOffice headless, profile tạm riêng, không mạng, timeout (docs/10)."""
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if exe is None:
        raise StepError("Máy chủ chưa cài LibreOffice nên chưa chuyển được tệp Office sang PDF")
    with tempfile.TemporaryDirectory(prefix="lo-profile-") as profile:
        proc = await asyncio.create_subprocess_exec(
            exe,
            "--headless",
            "--norestore",
            "--nolockcheck",
            f"-env:UserInstallation=file://{profile}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(outdir),
            str(src),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(proc.wait(), timeout_s)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise StepError(f"LibreOffice quá {timeout_s} giây") from None
    out = outdir / f"{src.stem}.pdf"
    if proc.returncode != 0 or not out.is_file():
        raise StepError("LibreOffice không chuyển được tệp sang PDF")
    return out


def count_pages(path: Path) -> int:
    """Số trang; PDF hỏng/mã hoá → lỗi tất định."""
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass or doc.is_encrypted:
                raise StepError("PDF có mật khẩu")
            n = int(doc.page_count)
    except StepError:
        raise
    except Exception as exc:
        raise StepError("Không đọc được PDF (tệp hỏng)") from exc
    if n < 1:
        raise StepError("PDF không có trang nào")
    return n


async def convert(settings: Settings, original_rel: str, package_id: uuid.UUID | None) -> tuple[str, int]:
    """Trả (đường dẫn PDF tương đối, số trang). PDF giữ nguyên; docx/xlsx → LibreOffice; KB ở `kb/`."""
    src = resolve(settings.UPLOAD_DIR, original_rel)
    if not src.is_file():
        raise StepError("Không tìm thấy tệp đã tải lên")
    if src.suffix.lower() == ".pdf":
        pages = await asyncio.to_thread(count_pages, src)
        return original_rel, pages
    rel = f"{package_id or KB_DIR}/{uuid.uuid4().hex}.pdf"
    dest = resolve(settings.UPLOAD_DIR, rel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".conv-") as tmp:
        out = await run_soffice(src, Path(tmp), settings.SOFFICE_TIMEOUT_S)
        pages = await asyncio.to_thread(count_pages, out)
        out.replace(dest)
    return rel, pages


# ---- Đọc cụm trang --------------------------------------------------------------------------------


def _tables_of(pdf_path: Path, number: int, page: pymupdf.Page) -> list[list[list[str | None]]] | None:
    """Bảng của một trang: chỉ mở pdfplumber ở trang mà PyMuPDF thấy có bảng."""
    try:
        if not page.find_tables().tables:
            return None
    except Exception:
        return None
    import pdfplumber

    try:
        with pdfplumber.open(pdf_path) as pdf:
            extracted = pdf.pages[number - 1].extract_tables()
    except Exception:
        return None
    out = [[[c for c in row] for row in t[:MAX_TABLE_ROWS]] for t in extracted if t]
    return out or None


def read_pages(pdf_path: Path, start: int, end: int) -> list[PageData]:
    """Đọc trang `start..end` (1-based). Chỉ giữ dữ liệu của cụm này trong RAM."""
    result: list[PageData] = []
    with pymupdf.open(pdf_path) as doc:
        for number in range(start, min(end, doc.page_count) + 1):
            page = doc.load_page(number - 1)
            text = page.get_text("text") or ""
            scanned = len(text.strip()) < SCAN_TEXT_MIN_CHARS and bool(page.get_images(full=False))
            tables = None if scanned else _tables_of(pdf_path, number, page)
            result.append(PageData(number, text.replace("\x00", ""), scanned, tables))
    return result


def render_page_png(pdf_path: Path, number: int, dpi: int) -> bytes:
    with pymupdf.open(pdf_path) as doc:
        pix = doc.load_page(number - 1).get_pixmap(dpi=dpi)
        data: bytes = pix.tobytes("png")
    return data


# ---- Chia chunk -----------------------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+|\n+")


def chunk_text(text: str, max_chars: int = CHUNK_MAX_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Cắt theo câu/đoạn tới `max_chars`, các chunk liền nhau chồng `overlap` ký tự. Trang rỗng → []."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    pieces = [p.strip() for p in _SENTENCE_END.split(text) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for piece in pieces:
        while len(piece) > max_chars:  # câu dài bất thường: cắt cứng
            head, piece = piece[:max_chars], piece[max_chars - overlap :]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if cur and len(cur) + 1 + len(piece) > max_chars:
            chunks.append(cur)
            tail = cur[-overlap:] if overlap else ""
            cur = f"{tail} {piece}".strip() if tail else piece
            if len(cur) > max_chars:
                cur = piece
        else:
            cur = f"{cur} {piece}".strip() if cur else piece
    if cur:
        chunks.append(cur)
    return chunks


# ---- Chunk Kho tri thức theo Điều/Khoản (BR-12) ----------------------------------------------------

_ARTICLE = re.compile(r"^\s*Điều\s+(\d+[a-zđ]?)\s*[.:]?", re.IGNORECASE)
_CLAUSE = re.compile(r"^\s*(?:Khoản\s+(\d+)|(\d{1,3})\.)\s+", re.IGNORECASE)


def chunk_kb(
    text: str, article: str = "", heading: str = "", max_chars: int = CHUNK_MAX_CHARS
) -> tuple[list[tuple[str, dict[str, str]]], str, str]:
    """Cắt một trang văn bản pháp lý tại ranh giới "Điều N." / "Khoản N" / "N. ".

    Mỗi chunk mang `meta = {article, clause}`; chunk của khoản được gắn dòng tiêu đề Điều để tra cứu có
    ngữ cảnh. Đoạn dài hơn `max_chars` cắt tiếp theo câu (chồng `CHUNK_OVERLAP`). `article`/`heading`
    truyền từ trang trước để Điều vắt trang vẫn đúng; trả kèm giá trị cuối cho trang sau.
    """
    segments: list[tuple[str, str, str, list[str]]] = []  # (article, heading, clause, lines)
    clause = ""
    lines: list[str] = []

    def flush() -> None:
        if any(x.strip() for x in lines):
            segments.append((article, heading, clause, list(lines)))
        lines.clear()

    for line in text.splitlines():
        if m := _ARTICLE.match(line):
            flush()
            article, heading, clause = m.group(1), line.strip(), ""
        elif m := _CLAUSE.match(line):
            flush()
            clause = m.group(1) or m.group(2) or ""
        lines.append(line)
    flush()

    out: list[tuple[str, dict[str, str]]] = []
    for art, head, cl, seg in segments:
        body = "\n".join(seg).strip()
        prefix = f"{head}\n" if cl and head and not body.startswith(head) else ""
        out += [(piece, {"article": art, "clause": cl}) for piece in chunk_text(prefix + body, max_chars)]
    return out, article, heading
