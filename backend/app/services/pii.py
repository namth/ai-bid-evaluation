"""Ẩn danh dữ liệu cá nhân trước khi gửi LLM, hoàn nguyên khi nhận về (BR-20, DEC-057, INV-7).

- `find_spans` thuần (không I/O): nhận diện CCCD/CMND, SĐT, email.
- `anonymize` / `restore` dùng một `TokenStore` để token ổn định theo gói (`[CCCD_3]`).
- Không che MST (10–13 số có từ khoá `MST`, `mã số thuế`, `mã số doanh nghiệp`).
- Không bao giờ log giá trị gốc hay nội dung văn bản.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from app.models.enums import PiiKind

CONTEXT_WINDOW = 30  # số ký tự trước số được tìm từ khoá ngữ cảnh
LLM_UNCERTAIN = "LLM_UNCERTAIN"

_LABEL: dict[PiiKind, str] = {PiiKind.CCCD: "CCCD", PiiKind.PHONE: "SDT", PiiKind.EMAIL: "EMAIL"}
_TOKEN_RE = re.compile(r"\[(CCCD|SDT|EMAIL)_(\d{1,9})\]")

_KW_CCCD = r"cccd|cmnd|cmtnd|căn\s+cước|chứng\s+minh"
_KW_PHONE = r"sđt|đt|điện\s+thoại|tel|mobile|di\s+động|hotline"
_KW_MST = r"mst|mã\s+số\s+thuế|mã\s+số\s+doanh\s+nghiệp"
_KEYWORD_RE = re.compile(
    rf"(?<!\w)(?:(?P<cccd>{_KW_CCCD})|(?P<phone>{_KW_PHONE})|(?P<mst>{_KW_MST}))(?!\w)", re.IGNORECASE
)

_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w-])")
_ID_RE = re.compile(r"(?<![\d.,+\-])(?:\d{12}|\d{9})(?![\d])")
_PHONE_PLAIN_RE = re.compile(r"(?<![\d.,+\-])0\d{9}(?![\d])")
_PHONE_GROUPED_RE = re.compile(r"(?<![\d.,+\-])0\d{3}[ .]\d{3}[ .]\d{3}(?![\d])")
_PHONE_INTL_RE = re.compile(r"(?<![\d.,])\+84[ .]?\d{2,3}[ .]?\d{3}[ .]?\d{3,4}(?![\d])")


@dataclass(frozen=True)
class Span:
    kind: PiiKind
    start: int
    end: int
    value: str


def _nearest_keyword(text: str, pos: int) -> str | None:
    """Loại từ khoá gần nhất (`cccd`/`phone`/`mst`) trong 30 ký tự ngay trước `pos`."""
    window_start = max(0, pos - CONTEXT_WINDOW)
    best: tuple[int, str] | None = None
    for m in _KEYWORD_RE.finditer(text, window_start, pos):
        group = m.lastgroup or ""
        if best is None or m.end() >= best[0]:
            best = (m.end(), group)
    return best[1] if best else None


def find_spans(text: str) -> list[Span]:
    """Các đoạn cần ẩn danh, không chồng lấn, theo thứ tự xuất hiện."""
    found: list[Span] = []

    def add(kind: PiiKind, m: re.Match[str]) -> None:
        found.append(Span(kind, m.start(), m.end(), m.group(0)))

    for m in _EMAIL_RE.finditer(text):
        add(PiiKind.EMAIL, m)
    for m in _ID_RE.finditer(text):
        if _nearest_keyword(text, m.start()) == "cccd":
            add(PiiKind.CCCD, m)
    for m in _PHONE_PLAIN_RE.finditer(text):
        if _nearest_keyword(text, m.start()) == "phone":
            add(PiiKind.PHONE, m)
    for rx in (_PHONE_GROUPED_RE, _PHONE_INTL_RE):
        for m in rx.finditer(text):
            if _nearest_keyword(text, m.start()) != "mst":
                add(PiiKind.PHONE, m)

    found.sort(key=lambda s: (s.start, -(s.end - s.start)))
    result: list[Span] = []
    for s in found:
        if not result or s.start >= result[-1].end:
            result.append(s)
    return result


class TokenStore(Protocol):
    """Bảng ánh xạ giá trị ⇄ token. Triển khai DB: `services/pii_store.py`."""

    async def token_for(self, kind: PiiKind, value: str) -> str: ...

    async def value_of(self, token: str) -> str | None: ...


class InMemoryTokenStore:
    """Dùng cho test và lời gọi không thuộc gói (KB): ánh xạ chỉ sống trong một lời gọi."""

    def __init__(self) -> None:
        self._by_value: dict[tuple[PiiKind, str], str] = {}
        self._by_token: dict[str, str] = {}

    async def token_for(self, kind: PiiKind, value: str) -> str:
        key = (kind, value)
        if key not in self._by_value:
            n = sum(1 for k, _ in self._by_value if k is kind) + 1
            token = format_token(kind, n)
            self._by_value[key] = token
            self._by_token[token] = value
        return self._by_value[key]

    async def value_of(self, token: str) -> str | None:
        return self._by_token.get(token)


def format_token(kind: PiiKind, n: int) -> str:
    return f"[{_LABEL[kind]}_{n}]"


async def anonymize(text: str, store: TokenStore) -> str:
    """Thay CCCD/SĐT/email bằng token ổn định. Văn bản không có PII được trả nguyên vẹn."""
    spans = find_spans(text)
    if not spans:
        return text
    out: list[str] = []
    pos = 0
    for s in spans:
        out.append(text[pos : s.start])
        out.append(await store.token_for(s.kind, s.value))
        pos = s.end
    out.append(text[pos:])
    return "".join(out)


@dataclass(frozen=True)
class Restored:
    text: str
    unknown_tokens: tuple[str, ...]

    @property
    def uncertain(self) -> list[str]:
        """Lý do Cần làm rõ (BR-20): output có token mà bảng ánh xạ không biết."""
        return [LLM_UNCERTAIN] if self.unknown_tokens else []


async def restore(text: str, store: TokenStore) -> Restored:
    """Hoàn nguyên token về giá trị gốc; token lạ giữ nguyên chuỗi và được báo lại."""
    unknown: list[str] = []
    out: list[str] = []
    pos = 0
    for m in _TOKEN_RE.finditer(text):
        value = await store.value_of(m.group(0))
        out.append(text[pos : m.start()])
        if value is None:
            unknown.append(m.group(0))
            out.append(m.group(0))
        else:
            out.append(value)
        pos = m.end()
    out.append(text[pos:])
    return Restored("".join(out), tuple(dict.fromkeys(unknown)))
