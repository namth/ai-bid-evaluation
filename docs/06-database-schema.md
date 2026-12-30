# 06 — Lược đồ dữ liệu

PostgreSQL 16 + `pgvector`. Khóa chính `uuid` (`gen_random_uuid()`) trừ `audit_logs` (`bigserial`). Mọi bảng có `created_at timestamptz default now()`; bảng sửa được có `updated_at`. Tiền = `bigint` (đồng); không cột `float`/`real`/`double` nào (DEC-036, TC-04). Postgres đồng thời là hàng đợi pipeline (DEC-054) — không có Redis.

## ERD rút gọn
```
users ─< package_assignments >─ packages ─< bidders ─< evaluations >─ criteria >─ criteria_sets
                                   │           │            ├─< citations >─ documents
                                   │           └─< documents ─< pages
                                   ├─< documents(HSMT)  └─< chunks (vector)
                                   ├─< pipeline_steps     evaluations ─< tool_calls
                                   ├─< pii_tokens
                                   └─< llm_usage
kb_documents ─ documents(kind=KB) ─< chunks              report_exports, audit_logs, refresh_tokens
```

## Bảng
### users
`id`, `email citext unique`, `password_hash text`, `full_name varchar(255)`, `role` enum `ADMIN|CHUYEN_VIEN|LANH_DAO`, `is_active bool default true`, `failed_logins int default 0`, `locked_until timestamptz null`.

### refresh_tokens
`id`, `user_id → users`, `token_hash text unique`, `expires_at`, `revoked_at null`. Index `(user_id)`.

### packages
`id`, `code varchar(50) unique`, `name varchar(500)`, `closing_date date` (nhập tay để hiển thị/đối chiếu; giá trị dùng để tính lấy từ E-HSMT có citation — DEC-049), `status` enum `DRAFT|PROCESSING|EXPERT_REVIEW|LEADER_REVIEW|COMPLETED`, `criteria_set_id → criteria_sets null`, `return_reason text null`, `completed_at null`, `created_by → users`. Index `(status)`.

### package_assignments
`package_id → packages`, `user_id → users`; PK `(package_id, user_id)`.

### bidders
`id`, `package_id → packages on delete cascade`, `name varchar(500)`, `tax_code varchar(13) null`, `bid_price_vnd bigint null check (>= 0)` (nhập tay để đối chiếu với giá trích từ Đơn dự thầu — DEC-049). Unique `(package_id, tax_code)` where `tax_code is not null`.

### documents
`id`, `kind` enum `HSMT|EHSDT|EHSDT_CLARIFICATION|KB`, `package_id null`, `bidder_id null`, `clarification_round int null`, `original_name varchar(500)`, `original_path text`, `pdf_path text null`, `sha256 char(64)`, `size_bytes bigint`, `page_count int null`, `status` enum `UPLOADED|PROCESSING|READY|FAILED`.
Check: `kind in ('EHSDT','EHSDT_CLARIFICATION')` ⇒ `bidder_id not null`; `kind='HSMT'` ⇒ `package_id not null and bidder_id is null`; `kind='KB'` ⇒ `package_id is null`; `kind='EHSDT_CLARIFICATION'` ⇔ `clarification_round >= 1` (DEC-053).

### pages
`id`, `document_id → documents cascade`, `page_number int` (bắt đầu từ 1), `text text`, `text_source` enum `PDF_TEXT|OCR` (DEC-052), `is_scanned bool`, `tables jsonb null`. Unique `(document_id, page_number)`.

### chunks
`id`, `document_id → documents cascade`, `scope` enum `PACKAGE|KB`, `page_start int`, `page_end int`, `text text`, `embedding vector(1024)` (DEC-026), `meta jsonb` (KB: `{article, clause}`). Index `(document_id)`; index HNSW `embedding vector_cosine_ops` **một phần** `WHERE scope='KB'` (DEC-056). Chunk hồ sơ thầu (`scope='PACKAGE'`) truy xuất bằng quét chính xác theo `document_id`.

### kb_documents
`id`, `doc_key varchar(100)` (vd `luat-dau-thau-22-2023`), `title varchar(500)`, `kb_type` enum `LAW|DECREE|CIRCULAR|INTERNAL`, `version int`, `effective_date date`, `status` enum `ACTIVE|SUPERSEDED`, `document_id → documents`. Unique `(doc_key, version)`; unique partial `(doc_key) where status='ACTIVE'` (DEC-041).

### criteria_sets
`id`, `name varchar(255)`, `is_template bool`, `source_set_id → criteria_sets null`, `package_id → packages null`, `locked_at null`. Check: `is_template` ⇔ `package_id is null`.

### criteria
`id`, `set_id → criteria_sets cascade`, `form` enum `MAU_01|MAU_02|MAU_02B`, `code varchar(20)` (STT: `2.1.1`), `parent_id → criteria null`, `title text`, `requirement text` (ngôn ngữ tự nhiên, DEC-037), `kind` enum `QUALITATIVE|QUANTITATIVE|GROUP`, `params jsonb null` (DEC-050, xem dưới), `requires_visual bool default false` (DEC-052), `mandatory bool default true`, `sort_order int`. Unique `(set_id, form, code)`.

`params` (kiểm bằng Pydantic khi ghi):
```json
{ "fields": [
    {"key": "dt_2023", "label": "Doanh thu 2023", "type": "money", "required": true},
    {"key": "dt_2024", "label": "Doanh thu 2024", "type": "money", "required": true},
    {"key": "dt_2025", "label": "Doanh thu 2025", "type": "money", "required": true}],
  "formula": "round_vnd(avg([dt_2023, dt_2024, dt_2025])) >= 8000000000" }
```
`type` ∈ `money|number|percent|date|text|bool`; `key` khớp `^[a-z][a-z0-9_]{0,39}$`; `formula` tuỳ chọn, chỉ tham chiếu `key` đã khai báo, hằng số phải có trong `requirement` (BR-06).

### evaluations
`id`, `bidder_id → bidders cascade`, `criterion_id → criteria`, `ai_result` enum `DAT|KHONG_DAT|CAN_LAM_RO|PENDING`, `ai_reason text`, `uncertain_reasons text[]`, `extracted_fields jsonb`, `calculation_steps jsonb`, `replay_ok bool null`, `legal_refs jsonb`, `ai_changed bool default false` (KQ AI đổi sau khi chạy lại, `expert_result` đã bị xoá — DEC-053), `expert_result` enum `DAT|KHONG_DAT null`, `expert_comment text null`, `reviewed_by → users null`, `reviewed_at null`, `model_name varchar(200)`, `prompt_version varchar(20)`. Unique `(bidder_id, criterion_id)`.

### citations
`id`, `evaluation_id → evaluations cascade`, `document_id → documents`, `file_name varchar(500)`, `page_number int`, `exact_quote text` (đã hoàn nguyên PII), `quote_verified bool`, `field_path varchar(200) null` (trường nào trong `extracted_fields`).

### tool_calls
`id`, `evaluation_id → evaluations cascade`, `seq int`, `origin` enum `AGENT|FORMULA` (DEC-050), `expression text`, `inputs jsonb` (`{biến: {"type": "money|number|percent|date", "value": "<chuỗi Decimal hoặc YYYY-MM-DD>", "field_path": "..."}}`), `result text`, `replay_result text null`, `replay_match bool null`. Unique `(evaluation_id, seq)`.

### pipeline_steps (đồng thời là hàng đợi — DEC-054, DEC-055)
`id`, `package_id → packages cascade null` (null = bước văn bản KB, DEC-074; check `package_id IS NOT NULL OR document_id IS NOT NULL`), `document_id null`, `bidder_id null`, `criterion_id null`, `step_type` enum `CONVERT|READ_BATCH|OCR_PAGE|EMBED_BATCH|EVALUATE|EXPORT`, `queue` enum `HEAVY|LLM`, `step_key varchar(200)` (vd `<doc>:p9-16`, `<bidder>:<criterion>`), `status` enum `PENDING|RUNNING|DONE|LOI`, `attempts int default 0`, `run_after timestamptz default now()` (backoff), `locked_by varchar(100) null`, `heartbeat_at timestamptz null`, `last_error text null`, `started_at`, `finished_at`.
Unique `(step_type, step_key)`. Index `(package_id, status)`; index một phần `(queue, run_after) WHERE status='PENDING'`. Chạy lại một bước = đặt lại bản ghi đó về `PENDING` (không tạo bản ghi mới). Trigger `AFTER INSERT OR UPDATE` → `pg_notify('pipeline_steps', queue)` khi status = PENDING.

### pii_tokens (DEC-057)
`id`, `package_id → packages cascade`, `token varchar(30)` (vd `[CCCD_3]`), `kind` enum `CCCD|PHONE|EMAIL`, `value text`. Unique `(package_id, token)`, unique `(package_id, kind, value)`. Chỉ backend đọc; không trả qua API, không log.

### llm_usage (DEC-059)
`id`, `package_id → packages null` (null = KB/hệ thống), `step_id → pipeline_steps null`, `role` enum `CHAT|VISION|EMBEDDING`, `model varchar(200)`, `prompt_tokens int`, `completion_tokens int`, `cost_usd numeric(12,6) null`, `latency_ms int`, `ok bool`. Index `(package_id)`. Không lưu nội dung prompt/response.

### worker_heartbeats (DEC-054)
`worker_id varchar(100)` PK, `seen_at timestamptz`, `queues text[]`. Worker cập nhật mỗi 30 s; `/health` báo `worker` = có bản ghi `seen_at` trong 60 s gần nhất.

### report_exports
`id`, `package_id`, `file_path text`, `is_draft bool`, `created_by → users`.

### chat_messages
Hỏi đáp AI theo nhà thầu (SCR-12, DEC-080). `id`, `bidder_id → bidders` (CASCADE), `user_id → users` (CASCADE), `role varchar(10)` CHECK `user|assistant`, `content text` (đã hoàn nguyên PII), `citations jsonb` `[{document_id|null, file_name, page_number, exact_quote, quote_verified}]`, `created_at`. Chỉ mục `(bidder_id, user_id, created_at)`. Migration `0003`.

### audit_logs (chỉ INSERT — DEC-021)
`id bigserial`, `actor_id → users null` (null = hệ thống), `action varchar(50)` (vd `PACKAGE_STATUS_CHANGED`, `EXPERT_RESULT_SET`, `CLARIFICATION_UPLOADED`, `REEVALUATE_REQUESTED`, `AI_RESULT_CHANGED`, `USER_CREATED`, `USER_UPDATED` — không bao giờ chứa mật khẩu/hash), `entity varchar(50)`, `entity_id uuid`, `before jsonb`, `after jsonb`, `ip inet null`, `created_at`.
Bảo vệ: trigger `BEFORE UPDATE OR DELETE` (mỗi dòng) và `BEFORE TRUNCATE` raise SQLSTATE `DT002`, chặn cả role chủ sở hữu; role ứng dụng chỉ có `INSERT, SELECT` (TC-05). Migration chạy bằng role chủ sở hữu riêng (DEC-061).

## Bất biến cấp DB
- `packages.status='COMPLETED'` ⇒ trigger chặn INSERT/UPDATE/DELETE `evaluations`, `criteria`, `criteria_sets`, `bidders`, `documents` thuộc gói, và UPDATE/DELETE chính dòng `packages` (TC-06). Lỗi SQLSTATE `DT001`; API ánh xạ thành `409 INVALID_STATE` (docs/07).
- Không cột số thực cho tiền (TC-04); `cost_usd` là `numeric`.
- `pipeline_steps`: trigger `AFTER INSERT OR UPDATE OF status … WHEN (NEW.status = 'PENDING')` gọi `pg_notify('pipeline_steps', queue)`.

## Role & migration (DEC-061)
- `dauthau` (chủ sở hữu) chạy `alembic upgrade head`; `dauthau_app` là role của api/worker.
- Migration `0001` tạo extension `citext`, `vector`; cấp quyền cho role trong `DATABASE_URL` (bỏ qua nếu trùng role đang chạy migration) và `ALTER DEFAULT PRIVILEGES` cho bảng tạo sau. Bảng mới cần quyền đặc biệt (như `audit_logs`) phải tự `REVOKE` trong migration của nó.
- Model ở `app/models/` là nguồn của autogenerate; test kiểm `alembic check` không có khác biệt và `downgrade base` gỡ sạch bảng + enum.
