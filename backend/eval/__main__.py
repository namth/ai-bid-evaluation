"""`make eval` — đo TC-35 trên bộ hồ sơ gán nhãn (DEC-077).

Chế độ thật: `python -m eval --package <UUID> --labels <nhãn.json>` đọc kết quả gói (chỉ SELECT) và ghi
`docs/qa/reports/QA-REPORT-YYYYMMDD-HHMM.md`; trượt ngưỡng → mã thoát 1.
`--dry-run`: dùng `eval/fixtures/dry_run.json` (dữ liệu giả, không cần DB/mạng), in báo cáo ra stdout.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from eval.model import FieldObs, Item, parse_labels
from eval.report import render
from eval.score import score

HERE = Path(__file__).resolve().parent
DRY_RUN = HERE / "fixtures" / "dry_run.json"
REPORT_DIR = HERE.parents[1] / "docs" / "qa" / "reports"


def items_from_json(raw: list[dict[str, Any]]) -> list[Item]:
    return [
        Item(
            bidder=str(r["bidder"]),
            form=str(r["form"]),
            code=str(r["code"]),
            ai_result=str(r["ai_result"]),
            citations_verified=tuple(bool(v) for v in r.get("citations_verified", [])),
            fields={
                k: FieldObs(str(v["value"]), bool(v["verified"])) for k, v in r.get("fields", {}).items()
            },
        )
        for r in raw
    ]


async def _load_real(package_id: uuid.UUID) -> tuple[list[Item], list[str], str]:
    from app.core.config import get_settings
    from app.core.db import Database
    from eval.load_db import load_items

    db = Database.from_url(get_settings().DATABASE_URL)
    try:
        async with db.sessionmaker() as session:
            return await load_items(session, package_id)
    finally:
        await db.dispose()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval", description="Đo độ chính xác TC-35")
    ap.add_argument("--dry-run", action="store_true", help="dùng dữ liệu giả trong eval/fixtures")
    ap.add_argument("--package", type=uuid.UUID, help="UUID gói đã chạy pipeline")
    ap.add_argument("--labels", type=Path, help="file nhãn JSON (để ngoài repo nếu chứa tên thật)")
    ap.add_argument("--out", type=Path, help="đường dẫn báo cáo; mặc định docs/qa/reports/")
    args = ap.parse_args(argv)
    now = datetime.now()

    if args.dry_run:
        data = json.loads(DRY_RUN.read_text(encoding="utf-8"))
        items = items_from_json(data["items"])
        labels = parse_labels(data["labels"])
        bidders = sorted({it.bidder for it in items} | {b for b, _f, _c in labels})
        source, model = "dry-run (eval/fixtures/dry_run.json, dữ liệu giả)", "fake"
    else:
        if args.package is None or args.labels is None:
            ap.error("chế độ thật cần --package và --labels (hoặc dùng --dry-run)")
        labels = parse_labels(json.loads(args.labels.read_text(encoding="utf-8")))
        items, bidders, model = asyncio.run(_load_real(args.package))
        source = f"gói {args.package}"

    result = score(items, labels)
    text = render(result, bidders=bidders, at=now, source=source, model=model)
    out: Path | None = args.out
    if out is None and not args.dry_run:
        out = REPORT_DIR / f"QA-REPORT-{now:%Y%m%d-%H%M}.md"
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"Đã ghi {out}")
    else:
        print(text)
    if args.dry_run:
        return 0
    return 0 if all(result.passes().values()) else 1


if __name__ == "__main__":
    sys.exit(main())
