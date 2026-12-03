"""Zip báo cáo của một gói (BR-13): TongHop + mỗi nhà thầu Mau01, Mau02/Mau02B (khi có tiêu chí), LamRo."""

from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from app.services.excel import common as c
from app.services.excel.lamro import build_lamro, has_clarifications
from app.services.excel.mau01 import build_mau01
from app.services.excel.mau02 import build_mau02
from app.services.excel.mau02b import build_mau02b
from app.services.excel.model import PackageReport
from app.services.excel.tonghop import build_tonghop


def zip_name(code: str, at: datetime, *, is_draft: bool) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", c.slug(code, 40)) or "GOI"
    return f"{safe}_{at:%Y%m%d-%H%M}{'_NHAP' if is_draft else ''}.zip"


def build_zip(report: PackageReport) -> bytes:
    buf = BytesIO()
    slugs = c.unique_slugs([b.name for b in report.bidders])
    with ZipFile(buf, "w", ZIP_DEFLATED) as zf:
        zf.writestr("TongHop.xlsx", build_tonghop(report))
        for slug, bidder in zip(slugs, report.bidders, strict=True):
            zf.writestr(f"Mau01_{slug}.xlsx", build_mau01(report, bidder))
            if bidder.rows02:
                zf.writestr(f"Mau02_{slug}.xlsx", build_mau02(report, bidder))
            if bidder.rows02b:
                zf.writestr(f"Mau02B_{slug}.xlsx", build_mau02b(report, bidder))
            if has_clarifications(bidder):
                zf.writestr(f"LamRo_{slug}.xlsx", build_lamro(report, bidder))
    return buf.getvalue()
