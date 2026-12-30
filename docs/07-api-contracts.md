# 07 — Hợp đồng API

Tiền tố `/api/v1` (DEC-034). JSON UTF-8. Xác thực bằng cookie `access_token` (httpOnly) — DEC-027. Tiền trả dạng **chuỗi số nguyên** (`"432300000"`) để tránh mất chính xác ở JS. Ngày `YYYY-MM-DD`, thời điểm ISO 8601 UTC.

## Định dạng lỗi
```json
{ "error": { "code": "VALIDATION_ERROR", "message": "Dữ liệu không hợp lệ", "details": { "code": ["Mã gói thầu đã tồn tại"] } } }
```

## Bảng mã lỗi
| HTTP | code | Khi nào |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Body/query sai |
| 401 | `UNAUTHENTICATED` | Thiếu/hết hạn token |
| 401 | `INVALID_CREDENTIALS` | Sai email/mật khẩu |
| 403 | `FORBIDDEN` | Sai vai trò |
| 404 | `PACKAGE_NOT_FOUND` | Không có hoặc ngoài phạm vi phân công (DEC-017) |
| 404 | `NOT_FOUND` | Tài nguyên khác |
| 405 | `METHOD_NOT_ALLOWED` | Sai phương thức HTTP |
| 409 | `INVALID_STATE` | Thao tác không hợp lệ ở trạng thái hiện tại (BR-01, BR-02) |
| 409 | `DUPLICATE` | Vi phạm unique |
| 409 | `REVIEW_INCOMPLETE` | Gửi lãnh đạo khi còn tiêu chí chưa có KQ chuyên gia |
| 413 | `FILE_TOO_LARGE` | > 200 MB |
| 415 | `UNSUPPORTED_FILE` | Không phải pdf/docx/xlsx |
| 422 | `COMMENT_REQUIRED` | KQ chuyên gia ≠ KQ AI mà thiếu nhận xét (DEC-040) |
| 429 | `RATE_LIMITED` | Vượt rate limit / khóa đăng nhập |
| 500 | `INTERNAL_ERROR` | Lỗi không lường trước; không lộ chi tiết, không log nội dung hồ sơ |
| 503 | `SERVICE_UNAVAILABLE` | DB không kết nối được (vd `/health`); LLM lỗi khi hỏi đáp (`/chat`) |
| 507 | `DISK_FULL` | Đĩa còn < `DISK_MIN_FREE_GB` |

LANH_DAO gọi endpoint ghi → 403; CHUYEN_VIEN ngoài phân công luôn nhận 404 `PACKAGE_NOT_FOUND` trước mọi kiểm quyền khác. Gói COMPLETED bị trigger DB từ chối (SQLSTATE `DT001`) → 409 `INVALID_STATE` `details.guard="PACKAGE_COMPLETED"`.

Guard chuyển trạng thái không đạt (vd thiếu E-HSMT, BR-01) → `409 INVALID_STATE` với `details.guard` (vd `"HSMT_REQUIRED"`, `"BIDDER_WITHOUT_EHSDT"`).

POST/PUT/PATCH/DELETE thiếu `Origin` hoặc `Origin` ngoài danh sách cho phép → `403 FORBIDDEN` với `details.guard="ORIGIN_MISMATCH"` (docs/10). `429 RATE_LIMITED` luôn có `details.retry_after_s`.

## Endpoint
Cột Quyền: A=ADMIN, C=CHUYEN_VIEN (P = chỉ gói được phân công), L=LANH_DAO.

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| POST | `/auth/login` | công khai | `{email,password}` → 200 `{id,email,full_name,role}` + set cookie `access_token`, `refresh_token`; 5 lần sai liên tiếp → khóa 15 phút (`429`, `details.retry_after_s`); 10 lần/phút/IP |
| POST | `/auth/refresh` | cookie refresh | Xoay vòng refresh token, trả như login; token cũ dùng lại → 401 (quá 10 s thì thu hồi mọi phiên của người dùng — DEC-062) |
| POST | `/auth/logout` | công khai | 204; thu hồi refresh trong cookie (nếu có) và xoá cookie — không đòi access còn hạn |
| GET | `/auth/me` | đã đăng nhập | `{id,email,full_name,role}` |
| GET/POST | `/users` | A | GET `{items:[{id,email,full_name,role,is_active,locked_until,created_at}]}`; POST `{email,full_name,role,password}` → 201, audit `USER_CREATED`; trùng email → `409 DUPLICATE` |
| PATCH | `/users/{id}` | A | `{full_name?, role?, is_active?, password?}`; đổi vai trò/khóa/đặt lại mật khẩu thu hồi refresh của người đó; `is_active=true` xoá khoá đăng nhập; Admin tự khóa/tự hạ quyền → `409 INVALID_STATE` `details.guard="SELF_LOCKOUT"`; audit `USER_UPDATED` |
| GET | `/audit-logs` | A | Lọc `actor_id, entity, from, to` (ngày, giờ VN), `page` (50 dòng/trang, mới nhất trước) → `{items:[{id, actor_id, actor_name, action, entity, entity_id, before, after, ip, created_at}], total, page, page_size}` |
| GET | `/packages` | A, L, C(P) | Lọc `status, q` (tìm mã/tên, không phân biệt hoa thường), `page` ≥ 1 (20 dòng/trang) → `{items:[{…gói, bidder_count}], total, page, page_size}` |
| POST | `/packages` | A, C | `{code, name, closing_date?, template_set_id?}` → 201 chi tiết gói; CV tự được phân công; `template_set_id` sai/không phải bộ mẫu → 400; trùng `code` → 409 `DUPLICATE`; audit `PACKAGE_CREATED` |
| GET | `/packages/{id}` | A, L, C(P) | Chi tiết + `bidders[]` + `assigned_user_ids` + `progress {total,pending,running,done,loi}`; `bid_price_vnd` là chuỗi |
| PATCH | `/packages/{id}` | A, C(P) | `{code?, name?, closing_date?}` chỉ khi DRAFT (khác → 409 `INVALID_STATE` `details.guard="NOT_DRAFT"`); audit `PACKAGE_UPDATED` |
| PUT | `/packages/{id}/assignments` | A | `{user_ids:[]}` thay toàn bộ; chỉ nhận CHUYEN_VIEN đang hoạt động (sai → 400 `user_ids`); có hiệu lực ngay; audit `ASSIGNMENTS_UPDATED` |
| POST | `/packages/{id}/bidders` | A, C(P) | DRAFT; `{name, tax_code?, bid_price_vnd?}` (MST 10 số hoặc 10-3; trùng MST trong gói → 409; giá là số nguyên đồng, nhận int hoặc chuỗi số); audit `BIDDER_CREATED` |
| PATCH/DELETE | `/packages/{id}/bidders/{bid}` | A, C(P) | DRAFT; audit `BIDDER_UPDATED/DELETED`; nhà thầu của gói khác → 404 `NOT_FOUND` |
| POST | `/packages/{id}/documents` | A, C(P) | multipart `file`, `kind`, `bidder_id?`; `HSMT`/`EHSDT` khi DRAFT; `EHSDT_CLARIFICATION` (bắt buộc `bidder_id`) khi EXPERT_REVIEW (BR-19) ; kiểm magic bytes + khớp đuôi (415 `UNSUPPORTED_FILE`, gồm PDF mật khẩu), > `MAX_UPLOAD_MB` → 413, đĩa thiếu → 507, 30 lần/giờ/người dùng → 429; ngoài DRAFT → 409 `guard=PACKAGE_NOT_DRAFT`; audit `DOCUMENT_UPLOADED`. `EHSDT_CLARIFICATION` làm ở TASK-031 (hiện 400); KB đi qua `/kb/documents` (DEC-066) |
| GET | `/packages/{id}/documents` | theo quyền gói | `{items}` (không lộ đường dẫn đĩa) |
| DELETE | `/documents/{id}` | A, C(P) | Chỉ khi gói DRAFT; xoá cả file; audit `DOCUMENT_DELETED` |
| GET | `/documents/{id}/pdf` | theo quyền gói / mọi vai trò cho KB | Stream PDF (hỗ trợ Range) |
| GET | `/documents/{id}/pages/{n}` | như trên | `{text, text_source, is_scanned}` — panel OCR / tô sáng trích dẫn (DEC-052) |
| POST | `/packages/{id}/start` | A, C(P) | DRAFT → PROCESSING (BR-01): guard `HSMT_REQUIRED`, `BIDDER_REQUIRED`, `BIDDER_WITHOUT_EHSDT` (`details.bidder_ids`), `CRITERIA_REQUIRED`; khoá bộ tiêu chí, tạo bước CONVERT cùng transaction |
| GET | `/packages/{id}/steps` | A, L, C(P) | `{items}`: bước pipeline (loại, luồng, `step_key`, trạng thái, `attempts`, `last_error`, thời điểm) |
| POST | `/packages/{id}/steps/{stepId}/retry` | A, C(P) | Chỉ bước LOI; reset attempts, đặt PENDING + chạy lại dây chuyền (BR-19); gói phải PROCESSING/EXPERT_REVIEW (409 `PACKAGE_NOT_RETRYABLE`); bước không phải LOI → 409 `STEP_NOT_FAILED`; bước của gói khác → 404; audit `STEP_RETRIED` |
| GET | `/packages/{id}/bidders/{bid}/evaluations` | A, L, C(P) | Theo `form`; gồm citations, tool_calls |
| GET | `/packages/{id}/bidders/{bid}/chat` | A, L, C(P) | Luồng hỏi đáp của **chính người gọi** `{items:[{id, role user\|assistant, content, citations[{document_id, file_name, page_number, exact_quote, quote_verified}], created_at}]}` (DEC-080) |
| POST | `/packages/{id}/bidders/{bid}/chat` | A, L, C(P) | `{question}` (1–2000 ký tự, bỏ khoảng trắng đầu/cuối) → 201 `{items:[câu hỏi, câu trả lời]}`; mọi trạng thái gói, không đổi dữ liệu đánh giá; lỗi LLM → 503 `SERVICE_UNAVAILABLE`, không lưu gì |
| DELETE | `/packages/{id}/bidders/{bid}/chat` | A, L, C(P) | 204; xoá luồng của người gọi |
| PUT | `/evaluations/{id}/expert` | C(P) | `{expert_result, expert_comment}`; chỉ EXPERT_REVIEW |
| POST | `/packages/{id}/bidders/{bid}/reevaluate` | A, C(P) | `{criterion_ids:[]}`; chỉ EXPERT_REVIEW; đặt EVALUATE về PENDING (BR-19) |
| POST | `/packages/{id}/submit` | C(P) | EXPERT_REVIEW → LEADER_REVIEW |
| POST | `/packages/{id}/approve` | L | LEADER_REVIEW → COMPLETED |
| POST | `/packages/{id}/return` | L | `{reason}` → EXPERT_REVIEW |
| GET | `/packages/{id}/summary` | A, L, C(P) | `{forms, is_draft, items[{index,name,tax_code,bid_price_vnd,conclusions{MAU_xx},fail_count,unclear_count,responsive,price_rank}], min_price_vnd, avg_price_vnd}`; `items` theo xếp hạng giá, nhà thầu không xếp hạng ở cuối (BR-17, DEC-076) |
| POST | `/packages/{id}/exports` | A, L, C(P) | Tạo bước EXPORT (luồng HEAVY); trả `ExportOut` (202). Chỉ khi gói ở EXPERT_REVIEW/LEADER_REVIEW/COMPLETED, ngược lại 409 `EXPORT_NOT_ALLOWED` |
| GET | `/packages/{id}/llm-usage` | A | `{items[{role,model,step_type,calls,failed_calls,prompt_tokens,completion_tokens,cost_usd,avg_latency_ms}], total_*}` theo vai trò model và bước (DEC-059); `cost_usd` là chuỗi thập phân; gói không có → 404 |
| GET | `/packages/{id}/exports` | A, L, C(P) | `{items:[ExportOut]}` 20 bản mới nhất (SCR-12) |
| GET | `/exports/{id}` | như gói | Trạng thái `PROCESSING`/`READY`/`FAILED` (suy ra từ bước EXPORT); ngoài phạm vi → 404 |
| GET | `/exports/{id}/download` | như gói | Tải zip khi `READY`; chưa sẵn sàng → 409 `EXPORT_NOT_READY` |
| GET/POST | `/criteria-sets` | GET: A, C; POST: A | GET: chỉ bộ mẫu `{items:[{id,name,source_set_id,item_count,created_at}]}`; POST `{name, source_set_id?}` → 201, có `source_set_id` thì nhân bản sâu bộ mẫu đó; audit `CRITERIA_SET_CREATED` |
| GET/PUT | `/criteria-sets/{id}` | Bộ mẫu: A (C chỉ xem); bộ của gói: A, C(P) sửa khi DRAFT, L xem | GET `{id,name,is_template,source_set_id,package_id,locked_at,items[]}`; `items` **phẳng** (`id,form,code,parent_code,title,requirement,kind,params,requires_visual,mandatory`), thứ tự mảng = `sort_order`. PUT `{name?, items[]}` thay toàn bộ cây: dòng có `id` được cập nhật tại chỗ (id ổn định), dòng mới tạo, dòng vắng bị xoá; lỗi → 400 với khoá `items.N.trường` (mã trùng, cha không phải GROUP, vòng lặp, `params` sai, công thức sai/hằng số không có trong `requirement`). Bộ gói đã khoá hoặc gói rời DRAFT → 409 `INVALID_STATE` `details.guard="CRITERIA_LOCKED"`; audit `CRITERIA_SET_UPDATED` |
| GET | `/kb/documents` | A, C, L | `{items}` bản ACTIVE (`?include_superseded=true` → mọi phiên bản), kèm `processing_status`, `page_count` |
| POST | `/kb/documents` | A | multipart `file` + `doc_key` (≤ 100), `title` (≤ 500), `kb_type` `LAW|DECREE|CIRCULAR|INTERNAL`, `effective_date?`; cùng `doc_key` → version+1, bản cũ SUPERSEDED (DEC-074); kiểm file/giới hạn như upload tài liệu gói; tạo bước CONVERT; audit `KB_DOCUMENT_UPLOADED` |
| GET | `/kb/documents/{id}` | A, C, L | Metadata + `chunks` (`text`, `page_start/end`, `meta{article,clause}`) + `versions`; không có → 404 |
| GET | `/health` | công khai | `{db, worker}` — `db`: `ok`/`error` (503 khi `error`); `worker`: `ok`/`stale`/`unknown` theo `worker_heartbeats` trong 60 s gần nhất |

## Payload mẫu
`GET /packages/{id}/bidders/{bid}/evaluations?form=MAU_02`
```json
{ "items": [{
  "id": "4c1e…", "criterion": {"id": "9b0d…", "form": "MAU_02", "code": "3.2", "title": "Doanh thu bình quân hằng năm", "requirement": "Doanh thu bình quân 3 năm gần nhất ≥ 8.000.000.000 VND", "kind": "QUANTITATIVE", "requires_visual": false},
  "ai_result": "DAT", "ai_reason": "Doanh thu bình quân 723.967.659.426 ≥ 8.000.000.000",
  "uncertain_reasons": [],
  "extracted_fields": {"doanh_thu_2023": "…", "doanh_thu_2024": "…", "doanh_thu_2025": "…"},
  "calculation_steps": [{"step": 1, "description": "Bình quân 3 năm", "expression": "round_vnd(avg([d23, d24, d25]))", "result": "723967659426"},
                        {"step": 2, "description": "So ngưỡng", "expression": "bq >= 8000000000", "result": "True"}],
  "replay_ok": true, "ai_changed": false,
  "citations": [{"file_name": "HSDT_NangLucTaiChinh.pdf", "page_number": 12, "exact_quote": "Doanh thu năm 2025: …", "quote_verified": true, "text_source": "PDF_TEXT", "document_id": "…"}],
  "expert_result": null, "expert_comment": null
}]}
```
