"""Báo cáo Markdown `docs/qa/reports/QA-REPORT-YYYYMMDD-HHMM.md` — tên nhà thầu thay bằng NT1, NT2…"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from eval.score import THRESHOLDS, Score

FORM_LABEL = {"MAU_01": "Mẫu 01", "MAU_02": "Mẫu 02", "MAU_02B": "Mẫu 02B"}


def _pct(x: Decimal) -> str:
    return f"{(x * 100).quantize(Decimal('0.1'))}%"


def render(score: Score, *, bidders: list[str], at: datetime, source: str, model: str) -> str:
    alias = {b: f"NT{i}" for i, b in enumerate(sorted(bidders), start=1)}

    def a(name: str) -> str:
        return alias.get(name, "NT?")

    passes = score.passes()
    lines = [
        f"# QA-REPORT {at:%Y-%m-%d %H:%M}",
        "",
        f"- Nguồn: {source}",
        f"- Model: {model}",
        f"- Nhà thầu: {len(alias)} (ẩn tên: NT1…)",
        f"- Tiêu chí có kết quả nhưng không có nhãn: {score.unlabeled}",
        "",
        "## Độ chính xác theo mẫu (TC-35)",
        "",
        "| Mẫu | Có nhãn | Đúng | Độ chính xác | Ngưỡng | Kết quả |",
        "|---|---|---|---|---|---|",
    ]
    for form, s in sorted(score.forms.items()):
        ok = "ĐẠT" if passes.get(form) else "KHÔNG ĐẠT"
        lines.append(
            f"| {FORM_LABEL.get(form, form)} | {s.labeled} | {s.correct} | {_pct(s.accuracy)} "
            f"| {_pct(THRESHOLDS.get(form, Decimal(0)))} | {ok} |"
        )
    lines += [
        "",
        "## Được chấp nhận / bị đánh dấu / sai",
        "",
        "| Mẫu | Chấp nhận (đúng nhãn) | Bị đánh dấu (Cần làm rõ) | Sai (DAT/KHONG_DAT ngược nhãn) |",
        "|---|---|---|---|",
    ]
    for form, s in sorted(score.forms.items()):
        lines.append(f"| {FORM_LABEL.get(form, form)} | {s.accepted} | {s.flagged} | {s.wrong} |")
    wrong = [f"{a(b)} / {c}" for s in score.forms.values() for b, c in s.wrong_codes]
    if wrong:
        lines += ["", "Tiêu chí sai: " + ", ".join(sorted(wrong))]
    if score.missing_items:
        lines += [
            "",
            "Có nhãn nhưng không có kết quả: "
            + ", ".join(f"{a(b)} / {f} / {c}" for b, f, c in score.missing_items),
        ]
    f = score.fields
    verified_ok = "ĐẠT" if passes["CITATION_VERIFIED_100"] else "KHÔNG ĐẠT"
    lines += [
        "",
        "## Citation và giá trị trích",
        "",
        f"- KQ DAT/KHONG_DAT có mọi citation `quote_verified`: {score.decided_all_verified}/{score.decided} "
        f"({_pct(score.verified_rate)}) — yêu cầu 100%: {verified_ok}",
        f"- Trường đúng: {f.correct}; sai giá trị: {f.wrong}; thiếu: {f.missing}; "
        f"trích ra không có citation xác minh: {f.unverified}",
        f"- **Giá trị bịa ra** (nhãn nói không có trong hồ sơ nhưng hệ thống vẫn trích): {f.fabricated}",
    ]
    if f.fabricated_keys:
        lines.append("  - " + ", ".join(f"{a(b)} / {c} / `{k}`" for b, c, k in f.fabricated_keys))
    overall = "ĐẠT" if all(passes.values()) else "KHÔNG ĐẠT"
    lines += ["", f"## Kết luận: {overall}", ""]
    return "\n".join(lines)
