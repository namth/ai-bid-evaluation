# dauthau — Hệ thống đánh giá E-HSDT nội bộ bằng AI

Đánh giá hồ sơ dự thầu theo Mẫu 01/02/02B, có trích dẫn trang và duyệt 2 cấp.

@CONTEXT.md

## Giai đoạn hiện tại
**Đặc tả xong (đã rà soát kiến trúc, DEC-047…060), bắt đầu M0.** Song song cần người dùng: spike AI (TASK-000, cần `.env` thật + hồ sơ mẫu) và duyệt prototype (TASK-007). Khi code, đi theo `docs/09-conventions.md` và thứ tự `docs/11-tasks.md`.

## Bản đồ thư mục
| Đường dẫn | Vai trò | Được sửa? |
|---|---|---|
| `docs/` | Tài liệu chuẩn duy nhất (DEC-015) | Có — cập nhật khi lệch |
| `docs/14-decisions.md` | Sổ quyết định, thắng mọi mâu thuẫn | Chỉ thêm DEC mới / đánh dấu thay thế |
| `backend/` | FastAPI, worker hàng đợi Postgres, Alembic, tests | Có |
| `frontend/` | Vite SPA (React Router) | Có |
| `deploy/` | compose, Caddyfile, `.env.example` | Có |
| `prototype/` | HTML tĩnh SCR-NN | Có |
| `samples/`, `File danh gia mau.xlsx` | Dữ liệu mẫu thật (CCCD, SĐT) | **Chỉ đọc, không commit** |
| `data/` | File upload/xuất lúc chạy | Không |

## Quy ước
- Giao diện và thông báo lỗi bằng tiếng Việt có dấu; mã lỗi `UPPER_SNAKE`.
- Prototype dùng Tailwind CDN và màu kết quả theo docs/03 (Đạt xanh, Không đạt đỏ, Cần làm rõ vàng).
- Accessibility: nút icon có `aria-label`, bảng tiêu chí điều hướng được bằng bàn phím.

## Quy tắc khi code thật
- Đặt tên theo docs/09; API `/api/v1` khớp đúng docs/07; schema khớp docs/06.
- **Không để LLM tự tính** — mọi số học và so sánh ngày qua `services/calc_tool.py`, phát lại theo BR-06.
- **Mọi trích xuất phải có citation đã xác minh**, giá trị input khớp quote (BR-03, BR-05).
- **Hàng đợi là `pipeline_steps` trong Postgres** (không Redis/ARQ); bước con tạo cùng transaction với bước cha DONE (BR-08).
- **Text gửi LLM đi qua `services/pii.py`** (BR-20); không bỏ qua ẩn danh.
- **Tiền là `int` đồng**, dùng `Decimal` + `round_vnd`; cấm `float`.
- **Chỉ `core/llm_client.py` import `openai`**; cấu hình model qua env.
- **Không nạp cả PDF vào RAM**; xử lý theo cụm `PDF_BATCH_PAGES`.
- **Chuyển trạng thái gói chỉ qua `services/state_machine.py`**; ghi audit trong cùng transaction; không UPDATE/DELETE `audit_logs`.
- Kiểm quyền và phạm vi gói ở backend (`core/deps.py`).
- Test LLM bằng fake client; không gọi mạng trong `make test`.
- Conventional Commits kèm `[TASK-NNN]`; nhánh `feat/TASK-NNN-...`.

## Lệnh hữu ích (khi đã có code)
```bash
make lint            # ruff + mypy + eslint + tsc
make test            # pytest unit + integration (cần compose test)
make e2e             # Playwright
make eval            # đo độ chính xác model thật (thủ công)
docker compose -f deploy/docker-compose.test.yml up -d --wait
```

## Bảo mật
Không đọc/commit: `.env*` (trừ `.env.example`), `data/`, `samples/` và `File danh gia mau.xlsx`, `*.dump`. Không log nội dung hồ sơ hay prompt. **Repo GitHub public** (DEC-047): fixture test chỉ dùng dữ liệu sinh/ẩn danh; chạy `pre-commit install` để có gitleaks + chặn file dữ liệu.

## Cách phối hợp
- Dự án **không** dùng mô hình phân vai Claude ↔ Antigravity (DEC-047 thay DEC-046): Claude Code tự viết code, test, docs; không `/giao-viec`, `/nghiem-thu`, `metrics.py`, máy thợ. Bộ `handoff/`, `scripts/`, `.agents/`, `AGENTS.md` ở gốc là đồ cũ, bị ignore, không commit.
- Task chạm bất biến INV-1…INV-8 (TASK-003, 004, 005, 008, 010, 011, 013, 014, 019, 020, 031): viết test bất biến trước, rà diff kỹ trước khi merge.

## Cách làm việc
- Trả lời bằng tiếng Việt có dấu.
- Trước khi sửa một module: đọc doc liên quan + `docs/14-decisions.md`.
- Code lệch docs → sửa docs cùng lúc hoặc ghi vào `docs/11` mục Tồn đọng; quyết định mới → thêm DEC.
- Không tạo file .md lẻ ngoài bộ chuẩn (DEC-015).
