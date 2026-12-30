#!/usr/bin/env python3
"""Hook pre-commit: chặn commit file dữ liệu/bí mật lên repo public (DEC-047, DEC-019).

Dùng: python3 tools/check_data_files.py <file>...  (pre-commit truyền danh sách file đang stage)
Thoát mã 1 và in lý do nếu có file bị chặn.
"""

from __future__ import annotations

import sys
from fnmatch import fnmatch
from pathlib import PurePosixPath

DATA_EXTS = {".xlsx", ".xls", ".xlsm", ".pdf", ".docx", ".doc", ".dump", ".csv", ".sql", ".zip"}
# Nơi được phép chứa file dữ liệu: chỉ dữ liệu sinh hoặc đã ẩn danh
ALLOWED_DATA = ("samples/*-an-danh.*", "backend/tests/fixtures/*")
BLOCKED_ALWAYS = ("File danh gia mau.xlsx", "data/*", "samples/*")
SECRET_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*")
SECRET_ALLOWED = (".env.example",)
LEGACY_KIT = ("handoff/*", "scripts/*", ".agents/*", "AGENTS.md")


def _match(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch(path, p) for p in patterns)


def reason(path: str) -> str | None:
    p = PurePosixPath(path).as_posix()
    name = PurePosixPath(p).name
    if _match(p, LEGACY_KIT):
        return "bộ phối hợp cũ không được đưa lên repo (DEC-047)"
    if _match(name, SECRET_PATTERNS) and not _match(name, SECRET_ALLOWED):
        return "file bí mật (.env/khóa)"
    allowed = _match(p, ALLOWED_DATA)
    if _match(p, BLOCKED_ALWAYS) and not allowed and p != "samples/README.md":
        return "dữ liệu thật (DEC-019)"
    if PurePosixPath(p).suffix.lower() in DATA_EXTS and not allowed:
        return "file dữ liệu ngoài samples/*-an-danh.* hoặc backend/tests/fixtures/"
    return None


def main(argv: list[str]) -> int:
    blocked = [(f, r) for f in argv if (r := reason(f))]
    for f, r in blocked:
        print(f"CHẶN {f}: {r}", file=sys.stderr)
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
