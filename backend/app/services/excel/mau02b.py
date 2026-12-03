"""Excel Mẫu số 02B (nhân sự chủ chốt): bảng tiêu chí theo vị trí + mỗi vị trí một bảng thông tin nhân sự
và một bảng quá trình công tác (BR-13, DEC-075).

Nhân sự lấy từ các trường đã trích `ns<N>_<thuộc tính>` và `ns<N>_ct<M>_<thời gian|đơn vị|vị trí>` của
tiêu chí lá tương ứng. Giá trị PII (CCCD, SĐT, email) đã được hoàn nguyên khi lưu kết quả LLM (DEC-057)
nên ghi nguyên văn — luôn dạng chuỗi để giữ số 0 đầu và chặn công thức.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from io import BytesIO

from openpyxl.worksheet.worksheet import Worksheet

from app.services.excel import common as c
from app.services.excel.mau01 import LAST_COL, render_form
from app.services.excel.model import BidderReport, PackageReport, Row

SHEET = "Mẫu số 02B"
MAX_PEOPLE = 20
MAX_HISTORY = 10
PERSON_ATTRS = ("ho_ten", "cccd", "trinh_do", "chung_chi", "so_nam_kn", "sdt", "email")
HISTORY_ATTRS = ("thoi_gian", "don_vi", "vi_tri")
_PERSON = re.compile(rf"^ns(\d{{1,2}})_({'|'.join(PERSON_ATTRS)})$")
_HISTORY = re.compile(rf"^ns(\d{{1,2}})_ct(\d{{1,2}})_({'|'.join(HISTORY_ATTRS)})$")

PERSON_HEADERS = (
    "STT",
    "Họ và tên",
    "Số CCCD/CMND",
    "Trình độ chuyên môn",
    "Chứng chỉ",
    "Số năm kinh nghiệm",
    "Điện thoại",
    "Email",
)
HISTORY_HEADERS = ("STT", "Họ và tên", "Thời gian", "Đơn vị công tác", "Vị trí / công việc")


@dataclass
class Person:
    info: dict[str, str] = field(default_factory=dict)
    history: list[dict[str, str]] = field(default_factory=list)


def people_of(row: Row) -> list[Person]:
    """Gom trường `ns<N>_…` của một tiêu chí thành danh sách nhân sự theo N (quá trình công tác theo M)."""
    info: dict[int, dict[str, str]] = {}
    hist: dict[int, dict[int, dict[str, str]]] = {}
    for key, value in row.fields:
        v = value.strip()
        if not v:
            continue
        if m := _PERSON.match(key):
            info.setdefault(int(m.group(1)), {}).setdefault(m.group(2), v)
        elif m := _HISTORY.match(key):
            hist.setdefault(int(m.group(1)), {}).setdefault(int(m.group(2)), {}).setdefault(m.group(3), v)
    people = []
    for n in sorted(set(info) | set(hist))[:MAX_PEOPLE]:
        entries = hist.get(n, {})
        people.append(Person(info.get(n, {}), [entries[k] for k in sorted(entries)][:MAX_HISTORY]))
    return people


def _header(ws: Worksheet, r: int, headers: tuple[str, ...]) -> None:
    for i, text in enumerate(headers):
        cell = c.put_text(ws, f"{chr(ord('A') + i)}{r}", text)
        cell.font = c.BOLD
        cell.alignment = c.CENTER
        cell.fill = c.FILL_HEADER


def _put_row(ws: Worksheet, r: int, values: list[str]) -> None:
    for i, value in enumerate(values):
        cell = c.put_text(ws, f"{chr(ord('A') + i)}{r}", value)
        cell.alignment = c.CENTER if i == 0 else c.WRAP


def _title(ws: Worksheet, r: int, text: str) -> None:
    ws.merge_cells(f"A{r}:{LAST_COL}{r}")
    c.put_text(ws, f"A{r}", text).font = c.BOLD


def _position(ws: Worksheet, r: int, row: Row, people: list[Person]) -> int:
    """Ghi hai bảng của một vị trí từ dòng `r`; trả dòng trống kế tiếp."""
    _title(ws, r, f"VỊ TRÍ {row.code}: {row.title}")
    r += 1
    c.put_text(ws, f"A{r}", "Bảng thông tin nhân sự").font = c.BOLD
    r += 1
    head = r
    _header(ws, r, PERSON_HEADERS)
    for i, p in enumerate(people, start=1):
        r += 1
        _put_row(ws, r, [str(i), *(p.info.get(a, "") for a in PERSON_ATTRS)])
    c.box(ws, f"A{head}:{chr(ord('A') + len(PERSON_HEADERS) - 1)}{r}")

    r += 2
    c.put_text(ws, f"A{r}", "Bảng quá trình công tác").font = c.BOLD
    r += 1
    head = r
    _header(ws, r, HISTORY_HEADERS)
    stt = 0
    for p in people:
        for h in p.history:
            stt += 1
            r += 1
            _put_row(ws, r, [str(stt), p.info.get("ho_ten", ""), *(h.get(a, "") for a in HISTORY_ATTRS)])
    c.box(ws, f"A{head}:{chr(ord('A') + len(HISTORY_HEADERS) - 1)}{r}")
    return r + 2


def build_mau02b(package: PackageReport, bidder: BidderReport) -> bytes:
    wb, ws, r = render_form(
        package,
        bidder,
        bidder.rows02b,
        sheet=SHEET,
        heading="BẢNG ĐÁNH GIÁ NHÂN SỰ CHỦ CHỐT — MẪU SỐ 02B",
    )
    for row in bidder.rows02b:
        if row.is_leaf and (people := people_of(row)):
            r = _position(ws, r, row, people)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


__all__ = ["SHEET", "Person", "build_mau02b", "people_of"]
