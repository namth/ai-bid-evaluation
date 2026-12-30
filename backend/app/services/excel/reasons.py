"""Diễn giải tiếng Việt cho mã lý do "Cần làm rõ" (BR-21) — không dùng LLM soạn văn bản."""

from __future__ import annotations

REASON_TEXT: dict[str, str] = {
    "MISSING_DATA": "Không tìm thấy dữ liệu cần thiết trong hồ sơ",
    "MISSING_CITATION": "Thiếu trích dẫn (tên file, trang, nguyên văn) cho dữ liệu trích xuất",
    "QUOTE_NOT_FOUND": "Đoạn trích dẫn không khớp với nội dung trang gốc",
    "VALUE_NOT_IN_QUOTE": "Giá trị trích xuất không có trong đoạn trích dẫn",
    "NUMBER_UNPARSEABLE": "Không đọc được chắc chắn giá trị số trong hồ sơ",
    "DATE_UNPARSEABLE": "Không đọc được chắc chắn ngày tháng trong hồ sơ",
    "INPUT_MISMATCH": "Dữ liệu đầu vào của phép tính không khớp với giá trị đã trích xuất",
    "VISUAL_CHECK_REQUIRED": "Cần kiểm tra bằng mắt (chữ ký, con dấu, hình ảnh)",
    "LLM_UNCERTAIN": "Hệ thống không đủ chắc chắn để kết luận",
    "REPLAY_MISMATCH": "Kết quả tính toán phát lại không khớp",
    "SCHEMA_INVALID": "Kết quả đánh giá tự động không hợp lệ",
    "STEP_FAILED": "Bước xử lý tự động bị lỗi",
}


def describe(code: str) -> str:
    return REASON_TEXT.get(code, "Cần chuyên viên xem xét")
