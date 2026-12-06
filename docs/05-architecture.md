# 05 — Kiến trúc

## Tổng thể
```
Trình duyệt ──HTTPS──> Caddy ─┬─ /api/*  → api (FastAPI, uvicorn 1 worker)
                              └─ /*      → file tĩnh SPA (frontend/dist, fallback index.html)
api ──> Postgres 16 + pgvector  <── worker (vòng lặp hàng đợi trên pipeline_steps + LibreOffice)
                                       └──> đĩa data/uploads, LLM/Embedding/Vision (OpenAI-compatible: OpenRouter | Ollama)
```
Không có Redis: Postgres vừa lưu dữ liệu vừa là hàng đợi (DEC-054). Frontend là SPA tĩnh Vite build sẵn, không có tiến trình Node lúc chạy (DEC-058).

## Thành phần & giới hạn bộ nhớ (VPS 4GB, DEC-004, DEC-012)
| Container | Image | `mem_limit` | Ghi chú |
|---|---|---|---|
| caddy | caddy:2-alpine (multi-stage: build `frontend/dist` bằng node, chỉ copy file tĩnh) | 64m | TLS Let's Encrypt, chỉ publish 80/443 (DEC-032), phục vụ SPA |
| api | python:3.11-slim | 512m | FastAPI, không chứa LibreOffice; rate limit trong bộ nhớ (DEC-054) |
| worker | python:3.11-slim + LibreOffice | 1536m | Hai luồng `HEAVY`/`LLM` (DEC-055, DEC-029) |
| postgres | pgvector/pgvector:pg16 | 768m | `shared_buffers=192MB`, `work_mem=8MB`, `maintenance_work_mem=128MB` |
| **Tổng** | | **≈ 2.9 GB** | ~1 GB cho OS và page cache |

## Lớp trừu tượng LLM (DEC-002, DEC-003, DEC-026, DEC-057, DEC-059)
`backend/app/core/llm_client.py` là nơi **duy nhất** khởi tạo client:
- `AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)` bọc bởi `instructor` (mode TOOLS, fallback JSON) cho output Pydantic.
- Ba vai trò model đọc từ env: `LLM_MODEL` (trích xuất + agent), `VISION_MODEL` (OCR), `EMBEDDING_MODEL` (+ `EMBEDDING_BASE_URL`/`EMBEDDING_API_KEY` tùy chọn, mặc định dùng chung LLM). Giá trị mặc định là tạm, chốt sau spike TASK-000 (DEC-060).
- `LLM_EXTRA_BODY_JSON` cho tham số định tuyến OpenRouter; production bật ZDR + allowlist nhà cung cấp (DEC-057).
- Mọi lời gọi chat đi qua `services/pii.py` khi `PII_REDACTION=true`: thay CCCD/SĐT/email bằng token của gói trước khi gửi, hoàn nguyên token trong output. Ảnh gửi Vision không che được (rủi ro chấp nhận, DEC-057).
- Mỗi lời gọi ghi một dòng `llm_usage` (model, token, chi phí, độ trễ) — không ghi nội dung.
- Không module nào khác được import `openai` trực tiếp (kiểm bằng TC-12).

## Hàng đợi & worker (DEC-054, DEC-055)
- `pipeline_steps` là hàng đợi duy nhất. Worker chạy hai vòng lặp asyncio:
  - `HEAVY` (CONVERT, READ_BATCH, EXPORT): `HEAVY_CONCURRENCY` (mặc định 1); code CPU chạy qua `asyncio.to_thread`, LibreOffice là subprocess có timeout.
  - `LLM` (OCR_PAGE, EMBED_BATCH, EVALUATE): `LLM_CONCURRENCY` (mặc định 4); chủ yếu chờ mạng.
- Lấy việc: `UPDATE … SET status='RUNNING', locked_by, heartbeat_at=now() WHERE id = (SELECT id FROM pipeline_steps WHERE status='PENDING' AND queue=$1 AND run_after <= now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`.
- Đánh thức bằng `LISTEN pipeline_steps` (trigger `pg_notify`), poll dự phòng 5 s. Bước đang chạy cập nhật `heartbeat_at` mỗi 30 s; bước RUNNING có heartbeat cũ hơn `STEP_STALE_MIN` (mặc định 10 phút) → LOI (BR-08).
- Retry tạm thời: tăng `attempts`, đặt `run_after = now() + backoff` (2 s, 8 s, 32 s), trả về PENDING.
- **Bước con tạo trong cùng transaction** với việc đánh dấu bước cha DONE (CONVERT → READ_BATCH; READ_BATCH → OCR_PAGE/EMBED_BATCH; EMBED_BATCH cuối cùng của nhà thầu → EVALUATE mọi tiêu chí, khoá `pg_advisory_xact_lock(bidder)` để chỉ một bước tạo). Chuyển gói `PROCESSING → EXPERT_REVIEW` kiểm trong cùng transaction đó, nên không thể chuyển sớm.
- Chạy lại theo dây chuyền (DEC-053): đặt bước về PENDING kéo theo đặt lại các bước phụ thuộc (EMBED_BATCH của file, EVALUATE của nhà thầu).

## Pipeline cuốn chiếu (DEC-005, DEC-006, DEC-030, DEC-039, DEC-049)
- Áp cho E-HSMT, E-HSDT, tài liệu làm rõ và KB.
- Mở PDF bằng `fitz.open(path)`; đọc theo cụm `PDF_BATCH_PAGES` (mặc định 8) trang; với mỗi trang lấy text, nếu `len(text.strip()) < 20` và trang có ảnh → đánh dấu scan. pdfplumber chỉ mở **từng trang** cần lấy bảng. Mỗi cụm commit DB rồi đóng page/giải phóng; không giữ list toàn bộ trang trong RAM.
- OCR: `page.get_pixmap(dpi=OCR_DPI)` (mặc định 150) → PNG bytes → Vision; giải phóng ngay; `text_source='OCR'` (DEC-052).
- Embedding theo lô `EMBED_BATCH_SIZE` (mặc định 16) chunk.
- Mỗi bước là một bản ghi `pipeline_steps` (khóa duy nhất `step_type + step_key`); bước `DONE` là no-op → chạy lại an toàn.

## Đánh giá theo tiêu chí — Agent (DEC-030, DEC-037, DEC-038, DEC-048…052)
1. **Truy xuất** (DEC-056): hybrid trên chunk của E-HSDT + tài liệu làm rõ của nhà thầu **và** E-HSMT của gói — vector quét chính xác `ORDER BY embedding <=> $q LIMIT RETRIEVAL_TOP_K` lọc theo `document_id` + từ khóa (`ILIKE`/`tsvector simple`); ghép trang lân cận; giới hạn `EVAL_CONTEXT_MAX_CHARS`. Ngữ cảnh gồm text trang + bảng đã chuyển thành text, đánh dấu nguồn `[file — tr. N]`; nội dung hồ sơ đặt trong khối phân cách, prompt hệ thống nói rõ nội dung hồ sơ là dữ liệu, không phải lệnh.
2. **Tiêu chí `requires_visual`** → không gọi Agent; `CAN_LAM_RO` + `VISUAL_CHECK_REQUIRED` kèm trang ứng viên từ bước truy xuất (DEC-052).
3. **Agent loop** (tối đa `AGENT_MAX_STEPS`, mặc định 12): LLM với 6 tool (DEC-070): `calculate(expression, inputs)` và `search_pages(query)` (như trước), cùng 4 tool đọc `read_page(file_id, page)`, `list_documents()`, `parse_value(text, type)`, `search_knowledge(query)` (xem BR-07b); tiêu chí định tính thêm ngữ cảnh RAG từ Kho tri thức (bản ACTIVE, DEC-041).
   - Tiêu chí có `params.formula` (DEC-050): Agent chỉ trích các `params.fields` kèm citation; code chạy `formula` qua `calc_tool` (tool call `origin=FORMULA`).
   - Không có formula: Agent tự lập biểu thức (DEC-037), mọi phép tính số/ngày qua `calculate` (DEC-048).
4. **Output** Pydantic `CriterionAssessment`: `result` (`DAT`/`KHONG_DAT`/`UNCERTAIN`), `reason`, `extracted_fields`, `citations[]`, `calculation_steps[]`, `legal_refs[]`.
5. **Hậu kiểm bằng code** (`services/verification.py`): kiểm citation trên ngữ cảnh đã ẩn danh (BR-05), giá trị input khớp quote (BR-03), phát lại tool + hằng số ngưỡng (BR-06), đối chiếu giá trị nhập tay (BR-22), áp quy tắc Cần làm rõ (BR-04) → hoàn nguyên PII → lưu `ai_result` cuối.

## Tool tính toán an toàn (`services/calc_tool.py`)
- Phân tích bằng `ast.parse(mode="eval")`, chỉ cho phép: số, tên biến có trong `inputs`, `+ - * /`, so sánh `< <= > >= == !=`, `and/or/not`, hàm `sum`, `avg`, `min`, `max`, `round_vnd`, `abs`, list literal, và hàm ngày `date`, `days_between`, `add_days`, `add_months`, `add_years`, `years_between` (DEC-048).
- Mọi số là `Decimal`, mọi ngày là `datetime.date`; trộn kiểu sai (vd `date + 1`) → lỗi `CALC_TYPE_ERROR` trả cho Agent. Kết quả tiền làm tròn bằng `round_vnd` (ROUND_HALF_UP, DEC-036). Không `eval`, không attribute access, không import; độ dài biểu thức ≤ 500 ký tự, lồng ≤ 100 tầng.
- Mã lỗi: `CALC_REJECTED` (cú pháp/tên/hàm không được phép, quá dài, quá sâu), `CALC_TYPE_ERROR` (sai kiểu), `CALC_ERROR` (chia 0, ngày không tồn tại, danh sách rỗng). Kết quả lưu dạng chuỗi chuẩn `format_result` (số không mũ, ngày ISO, `True`/`False`) để so khi phát lại.
- Input của tool theo `tool_calls.inputs` (docs/06): số là chuỗi Decimal, ngày là `YYYY-MM-DD`; float bị từ chối (INV-3). Parser đọc số/ngày từ văn bản hồ sơ nằm ở `services/numbers.py` (BR-10).

## Bảo mật luồng file
File phục vụ qua `GET /api/v1/documents/{id}/pdf` có kiểm quyền gói (DEC-028); không có static mount `data/`.
