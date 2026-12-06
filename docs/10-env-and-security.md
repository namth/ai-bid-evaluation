# 10 — Môi trường & Bảo mật

## `.env.example` (giá trị giả)
```dotenv
# Chung
APP_ENV=development              # development | test | production
DOMAIN=dauthau.example.com
ACME_EMAIL=admin@example.com
SECRET_KEY=change-me-64-random-chars
ACCESS_TOKEN_TTL_MIN=15
REFRESH_TOKEN_TTL_DAYS=7
CORS_ORIGINS=http://localhost:5173

# DB (đồng thời là hàng đợi — DEC-054)
DATABASE_URL=postgresql+asyncpg://dauthau_app:change-me-app@postgres:5432/dauthau
# Role chủ sở hữu, chỉ Alembic dùng (DEC-061); trống = dùng DATABASE_URL (chỉ dev)
MIGRATION_DATABASE_URL=postgresql+asyncpg://dauthau:change-me@postgres:5432/dauthau

# LLM (OpenAI-compatible) — DEC-003
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=sk-or-xxxxxxxx
LLM_MODEL=qwen/qwen-2.5-32b-instruct
LLM_TIMEOUT_S=120
# production (DEC-057), vd {"provider":{"zdr":true,"data_collection":"deny"}} — xác minh tên tham số OpenRouter ở TASK-000
LLM_EXTRA_BODY_JSON=
PII_REDACTION=true
VISION_MODEL=qwen/qwen-2.5-vl-72b-instruct
EMBEDDING_BASE_URL=
EMBEDDING_API_KEY=
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIM=1024

# Pipeline (DEC-055)
HEAVY_CONCURRENCY=1
LLM_CONCURRENCY=4
STEP_STALE_MIN=10
PDF_BATCH_PAGES=8
OCR_DPI=150
EMBED_BATCH_SIZE=16
RETRIEVAL_TOP_K=8
EVAL_CONTEXT_MAX_CHARS=24000
AGENT_MAX_STEPS=12
SOFFICE_TIMEOUT_S=180

# Lưu trữ
UPLOAD_DIR=/data/uploads
EXPORT_DIR=/data/exports
MAX_UPLOAD_MB=200
DISK_MIN_FREE_GB=5

# Seed admin lần đầu
BOOTSTRAP_ADMIN_EMAIL=admin@example.com
BOOTSTRAP_ADMIN_PASSWORD=change-me-strong
```
Khối trên khớp đúng các trường của `core/config.py` (kiểm bằng test). `deploy/.env.example` thêm hai biến chỉ dành cho compose (DEC-061): `POSTGRES_PASSWORD` (role chủ sở hữu `dauthau`, khởi tạo container postgres) và `APP_DB_PASSWORD` (role ứng dụng `dauthau_app`, tạo bằng `deploy/initdb/`). Compose tự ghép `DATABASE_URL` (api, worker) và `MIGRATION_DATABASE_URL` (chỉ api) từ hai biến này; hai URL trong file chỉ dùng khi chạy backend ngoài compose.

## Chính sách bảo mật
| Mảng | Quy định |
|---|---|
| Mật khẩu | argon2id (`argon2-cffi`, tham số mặc định RFC 9106); ≥ 12 ký tự; khóa 15 phút sau 5 lần sai liên tiếp; email không tồn tại vẫn so hash giả để thời gian phản hồi như nhau |
| Token | Access JWT HS256 15 phút, chỉ mang `sub` (vai trò, `is_active` đọc lại từ DB mỗi request); refresh 7 ngày ngẫu nhiên 256 bit, xoay vòng, lưu SHA-256 trong `refresh_tokens`; dùng lại token đã xoay sau 10 s → thu hồi mọi phiên (DEC-062). Cookie `HttpOnly; Secure; SameSite=Lax`: `access_token` path `/api`, `refresh_token` path `/api/v1/auth`. Đổi trạng thái (POST/PUT/PATCH/DELETE `/api/`) bắt buộc header `Origin` thuộc `https://DOMAIN` hoặc `CORS_ORIGINS` (chống CSRF), thiếu → 403 |
| Phân quyền | Kiểm ở backend cho mọi endpoint (docs/02, 07); frontend ẩn nút chỉ là UX |
| Rate limit | Đăng nhập 10/phút/IP; API chung 300/phút/người dùng; upload 30/giờ/người dùng — bộ đếm trong bộ nhớ tiến trình API (DEC-054); khoá đăng nhập lưu ở `users` |
| Upload | Chỉ pdf/docx/xlsx, kiểm **magic bytes** chứ không chỉ đuôi; ≤ 200 MB; lưu tên file sinh ngẫu nhiên, giữ `original_name` trong DB; PDF có mật khẩu → từ chối |
| Đường dẫn | Không ghép path từ input người dùng; tải file chỉ qua `document_id` |
| SSRF | Backend chỉ gọi ra `LLM_BASE_URL`, `EMBEDDING_BASE_URL` từ env; không nhận URL từ người dùng |
| LibreOffice | Chạy với profile tạm riêng, không mạng (`--norestore --nolockcheck`), timeout; macro bị tắt |
| Mạng | Chỉ Caddy publish 80/443; Postgres trong network nội bộ (DEC-032) |
| Dữ liệu nhạy cảm | E-HSDT chứa giá dự thầu, CCCD, SĐT → không log nội dung; log che email/SĐT; file mẫu thật không commit (DEC-019) |
| Gửi LLM bên thứ ba | DEC-057: production bật ZDR + allowlist nhà cung cấp; text gửi chat/embedding được ẩn danh CCCD/SĐT/email có hoàn nguyên (BR-20); **rủi ro còn lại được chấp nhận**: ảnh trang scan gửi Vision không che. Cần pháp chế xác nhận việc chuyển dữ liệu ra nước ngoài (Nghị định 13/2023, Luật Bảo vệ dữ liệu cá nhân 2025). GĐ2 (Ollama) loại bỏ rủi ro |
| Kiểm toán | `audit_logs` chỉ INSERT (DEC-021): trigger + role `dauthau_app` không có UPDATE/DELETE (DEC-061) |
| Repo public | pre-commit `gitleaks` + chặn file dữ liệu (DEC-047); không commit dữ liệu thật, kể cả trong fixture |
| Header | Caddy: HSTS, `X-Content-Type-Options`, `Referrer-Policy`, CSP mặc định `self` (cho phép `blob:` cho pdf.js worker) |

## File bí mật — không đọc, không commit
`.env`, `.env.local`, `.env.production`, `deploy/.env`, `data/**`, `samples/**` (trừ README và file đã ẩn danh), khóa SSH, file sao lưu `*.dump`.
