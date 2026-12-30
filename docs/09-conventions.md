# 09 — Quy chuẩn kỹ thuật

## Cấu trúc thư mục (DEC-042)
```
backend/
  app/
    api/v1/          # router FastAPI, mỗi phân hệ một file: auth.py, packages.py, documents.py, evaluations.py, kb.py, criteria.py, exports.py, users.py
    core/            # config.py (pydantic-settings), security.py (argon2, JWT, rate limit, kiểm Origin), llm_client.py, db.py (Database theo app), errors.py, deps.py (người dùng hiện tại, RBAC + phạm vi gói)
    models/          # SQLAlchemy 2.0 declarative: base.py, enums.py, core.py (người dùng/gói/tài liệu/tiêu chí), eval.py (đánh giá/hàng đợi/PII/audit)
    schemas/         # Pydantic v2 (request/response + LLM output)
    services/        # ingest/, eval/ (retrieval, agent, verification), calc_tool.py, numbers.py (số + ngày VN), pii.py, excel/, kb/, state_machine.py, audit.py, pipeline.py (tạo bước + dây chuyền)
    scripts/         # lệnh vận hành `python -m app.scripts.<tên>`: bootstrap_admin.py
    workers/         # queue.py (SKIP LOCKED + LISTEN/NOTIFY), runner.py (điểm vào `python -m app.workers.runner`, luồng HEAVY/LLM), steps/ (mỗi step_type một module)
  alembic/           # env.py async; versions/NNNN_*.py (autogenerate từ models + trigger/grant viết tay)
  alembic.ini
  tests/             # unit/, integration/, fakes/ (fake LLM)
  eval/              # bộ đánh giá model thật (make eval); spike/ (TASK-000)
  pyproject.toml  uv.lock
  Dockerfile       # 2 target: api (không LibreOffice), worker (+ LibreOffice)
frontend/            # Vite SPA (DEC-058)
  src/ (routes/ components/ lib/api/ (sinh từ OpenAPI) lib/ hooks/)  index.html  vite.config.ts
deploy/  docker-compose.yml  docker-compose.dev.yml (lớp phủ dev)  docker-compose.test.yml  Caddyfile  Dockerfile.caddy  .env.example
.pre-commit-config.yaml   # gitleaks + chặn file dữ liệu (DEC-047)
tools/check_data_files.py # hook chặn file dữ liệu/bí mật (dùng cả trong make lint)
Makefile
prototype/  samples/  docs/
```

## Đặt tên (DEC-043)
| Lớp | Quy ước |
|---|---|
| Python | module/hàm/biến `snake_case`, class `PascalCase`, hằng `UPPER_SNAKE` |
| Bảng DB | `snake_case` số nhiều; enum giá trị `UPPER_SNAKE` |
| API path | kebab-case số nhiều; JSON field `snake_case` |
| TypeScript | biến/hàm `camelCase`, component `PascalCase`, file component `PascalCase.tsx`, hook `useXxx` |
| Mã lỗi | `UPPER_SNAKE` (docs/07) |
| Biến môi trường | `UPPER_SNAKE` |

## Backend
- App tạo bằng factory: `uvicorn --factory app.main:create_app` (không tạo app lúc import).
- SQLAlchemy async, session theo request (`Depends`); service không gọi `commit()` trong vòng lặp lớn trừ pipeline cuốn chiếu (commit mỗi cụm).
- Kiểm quyền tập trung ở `core/deps.py`: `require_role(...)`, `get_package_scoped(id)` (trả 404 khi ngoài phạm vi).
- Mọi thay đổi trạng thái gói qua `services/state_machine.py`; mọi ghi KQ chuyên gia/chuyển trạng thái gọi `services/audit.py` trong **cùng transaction**.
- Tiền: `Decimal` → `int` đồng; cấm `float` cho tiền/% (ruff rule + TC-04).
- Lint: `ruff check`, `ruff format`, `mypy --strict app/services app/core`.

## Frontend
- Vite + React + React Router (SPA tĩnh, DEC-058); route theo docs/03; build `frontend/dist` do Caddy phục vụ.
- State server: TanStack Query; form: react-hook-form + zod; không Redux.
- Client API sinh từ `/openapi.json` (`openapi-typescript`), không viết tay kiểu response.
- PDF viewer: `react-pdf`; nhảy trang bằng `pageNumber`, tô sáng bằng tìm `exact_quote` trong text layer.
- Shadcn/UI; màu kết quả theo docs/03. Accessibility: mọi nút icon có `aria-label`, điều hướng bàn phím trong bảng tiêu chí (↑/↓, Enter mở citation).

## Git
- Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`), tiếng Việt hoặc Anh, kèm mã task: `feat(eval): agent tool tính [TASK-012]`.
- Nhánh `feat/TASK-NNN-mo-ta`; `main` luôn xanh (CI: ruff, mypy, pytest, eslint, tsc, build).
- Không commit: `.env*` (trừ `.env.example`), `data/`, `samples/*` trừ `samples/README.md` và file đã ẩn danh (DEC-019); bộ phối hợp cũ `handoff/`, `scripts/`, `.agents/`, `AGENTS.md` (DEC-047).
- Repo **public**: cài `pre-commit install` sau khi clone; hook chạy `gitleaks` và chặn `.xlsx/.pdf/.docx/.dump` ngoài `samples/*-an-danh.*` và `backend/tests/fixtures/` (DEC-047). Fixture test là dữ liệu sinh hoặc đã ẩn danh.
