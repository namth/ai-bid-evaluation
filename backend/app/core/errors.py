"""Định dạng lỗi chuẩn của API (docs/07, DEC-034).

Mọi lỗi trả về dạng::

    {"error": {"code": "<MA_LOI>", "message": "...", "details": {...}}}
"""

from __future__ import annotations

import logging
import traceback
from enum import StrEnum
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    FORBIDDEN = "FORBIDDEN"
    PACKAGE_NOT_FOUND = "PACKAGE_NOT_FOUND"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    INVALID_STATE = "INVALID_STATE"
    DUPLICATE = "DUPLICATE"
    REVIEW_INCOMPLETE = "REVIEW_INCOMPLETE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UNSUPPORTED_FILE = "UNSUPPORTED_FILE"
    COMMENT_REQUIRED = "COMMENT_REQUIRED"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    DISK_FULL = "DISK_FULL"


# (HTTP status, thông báo mặc định tiếng Việt)
ERROR_SPECS: dict[ErrorCode, tuple[int, str]] = {
    ErrorCode.VALIDATION_ERROR: (400, "Dữ liệu không hợp lệ"),
    ErrorCode.UNAUTHENTICATED: (401, "Chưa đăng nhập hoặc phiên đã hết hạn"),
    ErrorCode.INVALID_CREDENTIALS: (401, "Email hoặc mật khẩu không đúng"),
    ErrorCode.FORBIDDEN: (403, "Bạn không có quyền thực hiện thao tác này"),
    ErrorCode.PACKAGE_NOT_FOUND: (404, "Không tìm thấy gói thầu"),
    ErrorCode.NOT_FOUND: (404, "Không tìm thấy tài nguyên"),
    ErrorCode.METHOD_NOT_ALLOWED: (405, "Phương thức không được hỗ trợ"),
    ErrorCode.INVALID_STATE: (409, "Thao tác không hợp lệ ở trạng thái hiện tại"),
    ErrorCode.DUPLICATE: (409, "Dữ liệu đã tồn tại"),
    ErrorCode.REVIEW_INCOMPLETE: (409, "Còn tiêu chí chưa có kết quả chuyên gia"),
    ErrorCode.FILE_TOO_LARGE: (413, "Tệp vượt quá dung lượng cho phép"),
    ErrorCode.UNSUPPORTED_FILE: (415, "Định dạng tệp không được hỗ trợ"),
    ErrorCode.COMMENT_REQUIRED: (422, "Cần nhận xét khi kết quả chuyên gia khác kết quả AI"),
    ErrorCode.RATE_LIMITED: (429, "Thao tác quá nhanh, vui lòng thử lại sau"),
    ErrorCode.INTERNAL_ERROR: (500, "Lỗi hệ thống, vui lòng thử lại sau"),
    ErrorCode.SERVICE_UNAVAILABLE: (503, "Dịch vụ tạm thời không sẵn sàng"),
    ErrorCode.DISK_FULL: (507, "Ổ đĩa máy chủ sắp đầy, không thể lưu tệp"),
}

# Thông báo tiếng Việt cho các loại lỗi validate phổ biến của Pydantic v2.
_PYDANTIC_MESSAGES: dict[str, str] = {
    "missing": "Trường bắt buộc",
    "string_too_short": "Quá ngắn",
    "string_too_long": "Quá dài",
    "string_type": "Phải là chuỗi ký tự",
    "string_pattern_mismatch": "Sai định dạng",
    "int_type": "Phải là số nguyên",
    "int_parsing": "Phải là số nguyên",
    "bool_type": "Phải là đúng/sai",
    "bool_parsing": "Phải là đúng/sai",
    "greater_than": "Giá trị quá nhỏ",
    "greater_than_equal": "Giá trị quá nhỏ",
    "less_than": "Giá trị quá lớn",
    "less_than_equal": "Giá trị quá lớn",
    "date_type": "Ngày không hợp lệ",
    "date_parsing": "Ngày không hợp lệ",
    "date_from_datetime_parsing": "Ngày không hợp lệ",
    "uuid_parsing": "Mã định danh không hợp lệ",
    "uuid_type": "Mã định danh không hợp lệ",
    "enum": "Giá trị không nằm trong danh sách cho phép",
    "literal_error": "Giá trị không nằm trong danh sách cho phép",
    "json_invalid": "JSON không hợp lệ",
    "list_type": "Phải là danh sách",
    "dict_type": "Phải là đối tượng",
    "model_type": "Phải là đối tượng",
    "value_error": "Giá trị không hợp lệ",
    "extra_forbidden": "Trường không được phép",
}
_DEFAULT_FIELD_MESSAGE = "Giá trị không hợp lệ"
_LOC_PREFIXES = {"body", "query", "path", "header", "cookie"}


class AppError(Exception):
    """Lỗi nghiệp vụ có mã; service ném, handler chuyển thành JSON chuẩn."""

    def __init__(
        self,
        code: ErrorCode,
        message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        status_code, default_message = ERROR_SPECS[code]
        self.code = code
        self.status_code = status_code
        self.message = message or default_message
        self.details = details or {}
        super().__init__(f"{code}: {self.message}")


def error_body(code: ErrorCode | str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": str(code), "message": message, "details": details or {}}}


def _json_error(
    status_code: int, code: ErrorCode, message: str, details: dict[str, Any] | None = None
) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=error_body(code, message, details))


def validation_details(errors: list[Any]) -> dict[str, list[str]]:
    """Chuyển danh sách lỗi Pydantic thành `{trường: [thông báo,...]}`."""
    details: dict[str, list[str]] = {}
    for err in errors:
        loc = [str(p) for p in err.get("loc", ())]
        if loc and loc[0] in _LOC_PREFIXES:
            loc = loc[1:]
        field = ".".join(loc) or "_"
        err_type = str(err.get("type", ""))
        ctx_error = (err.get("ctx") or {}).get("error")
        if err_type == "value_error" and isinstance(ctx_error, ValueError) and str(ctx_error):
            # validator tự viết đã ném ValueError với thông báo tiếng Việt
            msg = str(ctx_error)
        else:
            msg = _PYDANTIC_MESSAGES.get(err_type, _DEFAULT_FIELD_MESSAGE)
        details.setdefault(field, [])
        if msg not in details[field]:
            details[field].append(msg)
    return details


_HTTP_STATUS_TO_CODE: dict[int, ErrorCode] = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    413: ErrorCode.FILE_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_FILE,
    429: ErrorCode.RATE_LIMITED,
    503: ErrorCode.SERVICE_UNAVAILABLE,
}


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    err = cast(AppError, exc)
    return _json_error(err.status_code, err.code, err.message, err.details)


async def _validation_handler(_: Request, exc: Exception) -> JSONResponse:
    errors = list(cast(RequestValidationError, exc).errors())
    code = ErrorCode.VALIDATION_ERROR
    return _json_error(ERROR_SPECS[code][0], code, ERROR_SPECS[code][1], validation_details(errors))


async def _http_handler(_: Request, exc: Exception) -> JSONResponse:
    status_code = cast(StarletteHTTPException, exc).status_code
    code = _HTTP_STATUS_TO_CODE.get(status_code)
    if code is None:
        code = ErrorCode.INTERNAL_ERROR if status_code >= 500 else ErrorCode.VALIDATION_ERROR
    return _json_error(status_code, code, ERROR_SPECS[code][1])


async def _unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    # Không lộ chi tiết lỗi ra client. Message của exception có thể chứa nội dung hồ sơ/PII
    # nên chỉ log loại lỗi + các frame traceback, không log str(exc) (DEC-019, TC-30).
    frames = "".join(traceback.format_tb(exc.__traceback__))
    logger.error("Lỗi không xử lý: %s\n%s", type(exc).__name__, frames)
    code = ErrorCode.INTERNAL_ERROR
    return _json_error(ERROR_SPECS[code][0], code, ERROR_SPECS[code][1])


# SQLSTATE riêng của trigger DB (DEC-061)
_SQLSTATE_PACKAGE_COMPLETED = "DT001"


async def _db_handler(request: Request, exc: Exception) -> JSONResponse:
    """Trigger khoá gói COMPLETED (DT001) → 409 INVALID_STATE; lỗi DB khác → 500 chung."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(getattr(orig, "__cause__", None), "sqlstate", None)
    if sqlstate == _SQLSTATE_PACKAGE_COMPLETED:
        code = ErrorCode.INVALID_STATE
        return _json_error(
            ERROR_SPECS[code][0], code, "Gói thầu đã hoàn tất, không thể sửa", {"guard": "PACKAGE_COMPLETED"}
        )
    return await _unhandled_handler(request, exc)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)
    app.add_exception_handler(DBAPIError, _db_handler)
    app.add_exception_handler(Exception, _unhandled_handler)


__all__ = [
    "ERROR_SPECS",
    "AppError",
    "ErrorCode",
    "error_body",
    "register_error_handlers",
    "validation_details",
]
