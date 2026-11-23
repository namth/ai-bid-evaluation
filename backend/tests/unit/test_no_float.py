"""TC-04 phần tĩnh (INV-3): không gọi `float(...)` trong app/; phần schema ở tests/integration."""

from __future__ import annotations

import ast

from tests.conftest import REPO_ROOT

BACKEND = REPO_ROOT / "backend"


def test_khong_goi_float_trong_app() -> None:
    offenders = []
    for path in (BACKEND / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
                offenders.append(f"{path.relative_to(BACKEND)}:{node.lineno}")
    assert offenders == []
