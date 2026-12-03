# 11 — Milestone & Task

Mỗi task vừa một phiên làm việc (≈ ≤ 10 file). Claude Code tự viết code, test và docs (DEC-047). DoD chung cho mọi task: `make lint` xanh, test nêu trong task xanh, task chạm bất biến INV-1…INV-8 phải có test bất biến tương ứng xanh trước khi merge, cập nhật docs nếu lệch.

Lệnh xác minh chạy từ gốc repo; `T=docker compose -f deploy/docker-compose.test.yml` là môi trường test (Postgres thật).

## M0 — Nền móng
| ID | Việc | Phụ thuộc | DoD | Lệnh xác minh tự động |
|---|---|---|---|---|
| TASK-000 | **Spike AI** (DEC-060): script `backend/eval/spike/` trên 1–2 bộ hồ sơ thật — OCR trang scan, tỷ lệ `quote_verified`, độ chính xác Mẫu 01, tool calling của 2–3 model ứng viên (gồm DeepSeek V4-Pro qua OpenRouter ZDR — DEC-063); so sánh với LangExtract (gọi LLM trực tiếp, chỉ trên dữ liệu ẩn danh/ZDR) và Docling (đo RAM đỉnh trên PDF 300–500 trang, giới hạn worker 1,5 GB); xác minh nhà cung cấp embedding `bge-m3` 1024 chiều và tham số ZDR của OpenRouter | — | Báo cáo `docs/qa/reports/SPIKE-*.md`; DEC mới chốt `LLM_MODEL`, `VISION_MODEL`, `EMBEDDING_BASE_URL` | Thủ công (cần `.env` thật và hồ sơ mẫu — người dùng chạy) |
| TASK-001 | Khung backend: `uv`, FastAPI app, `core/config.py` (đọc toàn bộ biến docs/10), `core/errors.py` (định dạng lỗi docs/07), `GET /api/v1/health`, ruff/mypy, `Makefile` (lint, test, e2e, eval), `.pre-commit-config.yaml` (gitleaks + chặn file dữ liệu, DEC-047) | — | Health trả `{db, worker}` (`worker` lấy từ `worker_heartbeats` (TASK-010)); lỗi chuẩn hóa | `make lint && cd backend && uv run pytest tests/unit/test_errors.py tests/unit/test_config.py -q` |
| TASK-002 | `deploy/docker-compose.yml` (4 service: caddy, api, worker, postgres; `mem_limit` docs/05) + `docker-compose.dev.yml` + `docker-compose.test.yml` + `.env.example` + `backend/Dockerfile` (target api/worker) + `Dockerfile.caddy` (multi-stage build SPA, build được từ TASK-006) | 001 | Stack dev lên được; Postgres có `vector` | `uv run --project backend pytest backend/tests/unit/test_compose_limits.py -q` (TC-31) && `$T up -d --wait && curl -fsS localhost:8000/api/v1/health` |
| TASK-003 | Alembic: toàn bộ bảng docs/06 (gồm `pii_tokens`, `llm_usage`, cột hàng đợi của `pipeline_steps`, trigger `pg_notify`), enum, index HNSW một phần cho KB, trigger audit chỉ INSERT, trigger khóa gói COMPLETED, role DB app | 002 | `alembic upgrade head` sạch; downgrade được | `$T up -d --wait postgres && cd backend && DAUTHAU_REQUIRE_DB=1 uv run pytest tests/integration/test_schema.py -q` (TC-04, TC-05, TC-06 phần trigger) |
| TASK-004 | Auth: argon2, JWT cookie, refresh xoay vòng, khóa đăng nhập, rate limit trong bộ nhớ (DEC-054), kiểm `Origin`, `require_role`, users API, seed admin | 003 | Đăng nhập/làm mới/đăng xuất chạy | `cd backend && uv run pytest tests/integration/test_auth.py tests/integration/test_users.py -q` (TC-26, TC-28) |
| TASK-005 | `services/audit.py`, `services/state_machine.py` (BR-01, gồm guard HSMT), packages/bidders/assignments API, `get_package_scoped` (BR-18) | 004 | Mọi chuyển trạng thái có audit | `cd backend && uv run pytest tests/integration/test_state_machine.py tests/integration/test_scope.py -q` (TC-07, TC-08, TC-48 phần guard) |
| TASK-006 | Khung frontend Vite SPA (DEC-058): React Router, Tailwind, Shadcn, client OpenAPI, layout + thanh bên, SCR-01, SCR-02 (4 trạng thái UI) | 005 | Đăng nhập → danh sách gói | `cd frontend && pnpm lint && pnpm tsc --noEmit && pnpm build` |
| TASK-007 | Prototype HTML tĩnh SCR-02, 04, 05 (gồm panel OCR, nhãn "KQ AI đã thay đổi"), 06, 10 (soạn `params`) trong `prototype/` (dữ liệu giả, đã ẩn danh) | — | Người dùng duyệt (DEC-023) | `test -f prototype/scr-05.html && npx -y html-validate prototype/*.html` |

## M1 — MVP Mẫu 01 end-to-end
| ID | Việc | Phụ thuộc | DoD | Lệnh xác minh tự động |
|---|---|---|---|---|
| TASK-008 | `core/llm_client.py` (chat + instructor, vision, embedding, `LLM_EXTRA_BODY_JSON`), `services/pii.py` (BR-20) gắn bắt buộc vào chat/embedding, ghi `llm_usage`, kiểm chiều embedding khi worker khởi động, `tests/fakes/fake_llm.py` (server OpenAI-compatible giả) | 001, 003 | Chỉ một nơi import `openai`; prompt tới fake không chứa PII | `cd backend && uv run pytest tests/unit/test_llm_client.py tests/unit/test_pii.py -q` (TC-12, TC-25, TC-46, TC-47) |
| TASK-009 | Upload tài liệu: magic bytes, size, PDF mật khẩu, lưu `UPLOAD_DIR`, kiểm đĩa, `GET documents/{id}/pdf` (Range), `pages/{n}` (kèm `text_source`) | 005 | Upload/tải qua kiểm quyền | `cd backend && uv run pytest tests/integration/test_documents.py -q` (TC-27, TC-08 phần pdf) |
| TASK-010 | Hàng đợi Postgres (DEC-054, DEC-055): `workers/queue.py` (SKIP LOCKED, LISTEN/NOTIFY, heartbeat, `run_after` backoff), `workers/runner.py` (luồng HEAVY/LLM), `services/pipeline.py` (bước con cùng transaction, dây chuyền chạy lại), `POST start`, `GET steps`, `POST retry`, tự chuyển EXPERT_REVIEW | 008, 009 | BR-08 đủ | `cd backend && uv run pytest tests/integration/test_pipeline_steps.py tests/integration/test_queue.py -q` (TC-16, TC-17, TC-44, TC-45) |
| TASK-011 | Ingest PDF cuốn chiếu cho HSMT/EHSDT (PyMuPDF, pdfplumber từng trang), OCR Vision trang scan (`text_source`), chunk + embedding (`scope=PACKAGE`) | 010 | RSS đỉnh ≤ 600 MB với 500 trang | `cd backend && uv run pytest tests/integration/test_ingest.py -q` (TC-09, TC-15) |
| TASK-012 | Bộ tiêu chí: API bộ mẫu + bộ của gói, nhân bản sâu, khóa, `params` (Pydantic) + `requires_visual`; seed bộ mẫu "Hàng hóa CNTT — Mẫu 01, 02, 02B" | 005 | BR-15, BR-21 phần lưu | `cd backend && uv run pytest tests/integration/test_criteria.py -q` (TC-29) |
| TASK-019 | `services/calc_tool.py` (AST an toàn, Decimal, `round_vnd`, kiểu ngày — DEC-048) + `services/numbers.py` parser số + ngày VN | 001 | BR-07, BR-10 | `cd backend && uv run pytest tests/unit/test_calc_tool.py tests/unit/test_numbers.py -q` (TC-01, TC-02, TC-03, TC-36) |
| TASK-013 | Đánh giá Mẫu 01: retrieval hybrid quét chính xác (DEC-056, gồm HSMT), Agent (output `CriterionAssessment`, tool `calculate` cho ngày + 4 tool đọc `read_page`/`list_documents`/`parse_value`/`search_knowledge`, DEC-070, BR-07b), `requires_visual`, `services/verification.py` (BR-03, BR-04, BR-05 mới, BR-22), lưu evaluations/citations | 011, 012, 019 | Mỗi tiêu chí Mẫu 01 có KQ AI | `cd backend && uv run pytest tests/unit/test_verification.py tests/integration/test_evaluate.py -q` (TC-10, TC-13, TC-14, TC-30, TC-37, TC-38, TC-41, TC-48, TC-49) |
| TASK-014 | API evaluations (`GET …/evaluations`, `PUT /evaluations/{id}/expert`) + KQ chuyên gia; submit/approve/return đã có từ TASK-005 | 013 | BR-02, BR-16 | `cd backend && uv run pytest tests/integration/test_review.py -q` (TC-06, TC-19, TC-20) |
| TASK-015 | Frontend SCR-03, SCR-04 (HSMT bắt buộc, nhà thầu, upload, tiến độ polling, chạy lại bước) | 006, 010 | 4 trạng thái UI | `cd frontend && pnpm tsc --noEmit && pnpm exec playwright test e2e/packages.spec.ts` (TC-34 phần SCR-04) |
| TASK-016 | Frontend SCR-05 chia đôi: react-pdf, nhảy trang, tô sáng quote, panel OCR + nhãn "từ OCR", bảng Mẫu 01, form KQ chuyên gia | 014, 015 | Click citation nhảy đúng trang | `cd frontend && pnpm exec playwright test e2e/review.spec.ts` (TC-32) |
| TASK-017 | `ExcelReportGenerator` Mẫu 01 + `LamRo_<NT>.xlsx` + bước EXPORT + zip + `POST exports`/`GET exports/{id}` | 014 | Bố cục khớp mẫu, KẾT LUẬN bằng công thức | `cd backend && uv run pytest tests/unit/test_excel_mau01.py tests/unit/test_excel_lamro.py tests/integration/test_export.py -q` (TC-21, TC-22 phần Mẫu 01) |
| TASK-018 | Frontend SCR-06 tối thiểu: Duyệt / Trả về / Xuất | 016, 017 | Luồng 2 cấp chạy trọn | `cd frontend && pnpm exec playwright test e2e/approval.spec.ts` (TC-33) |

## M2 — Mẫu 02 (định lượng) + làm rõ
| ID | Việc | Phụ thuộc | DoD | Lệnh xác minh tự động |
|---|---|---|---|---|
| TASK-020 | Agent định lượng: tool `calculate`/`search_pages`, `params.formula` (`origin=FORMULA`), lưu `tool_calls`, `calculation_steps`, phát lại BR-06 (gồm hằng số ngưỡng, `VALUE_NOT_IN_QUOTE`) | 013, 019 | `replay_ok` đúng | `cd backend && uv run pytest tests/unit/test_replay.py tests/integration/test_evaluate_quantitative.py -q` (TC-11, TC-39, TC-40) |
| TASK-021 | Bước CONVERT: LibreOffice headless (profile tạm, timeout) cho docx/xlsx | 010 | BR-08 lỗi tất định | `cd backend && uv run pytest tests/integration/test_convert.py -q` (TC-18) |
| TASK-022 | Bảng hợp đồng tương tự (pdfplumber), seed tiêu chí Mẫu 02 (kèm `params`), Excel Mẫu 02 (`SUM`), tab Mẫu 02 ở SCR-05 | 017, 020 | Bố cục khớp sheet "Mẫu số 02" | `cd backend && uv run pytest tests/unit/test_excel_mau02.py -q` (TC-21, TC-22 phần Mẫu 02) |
| TASK-031 | Làm rõ E-HSDT (BR-19): upload `EHSDT_CLARIFICATION` ở EXPERT_REVIEW, `POST reevaluate`, dây chuyền chạy lại, giữ/xoá `expert_result` theo `ai_result`, `ai_changed`; UI SCR-04/SCR-05 | 014, 010 | Luồng làm rõ chạy trọn | `cd backend && uv run pytest tests/integration/test_clarification.py -q` (TC-42, TC-43) |

## M3 — Mẫu 02B, Kho tri thức, tổng hợp
| ID | Việc | Phụ thuộc | DoD | Lệnh xác minh tự động |
|---|---|---|---|---|
| TASK-023 | Kho tri thức: upload, chunk Điều/Khoản (`scope=KB`), version/SUPERSEDED, RAG (HNSW + iterative scan) trong Agent định tính, `legal_refs`; SCR-07, SCR-08 | 011, 013 | BR-12 | `cd backend && uv run pytest tests/integration/test_kb.py -q` (TC-24) |
| TASK-024 | Mẫu 02B: schema nhân sự + quá trình công tác, seed tiêu chí, Excel 02B (PII hoàn nguyên), tab 02B ở SCR-05 | 022 | Bố cục khớp sheet "Mẫu số 02B" | `cd backend && uv run pytest tests/unit/test_excel_mau02b.py -q` (TC-22 phần 02B) |
| TASK-025 | Frontend SCR-09, SCR-10 soạn bộ tiêu chí (cây, kéo thả, soạn `params`, cờ `requires_visual`) | 012 | Khóa khi rời DRAFT | `cd frontend && pnpm exec playwright test e2e/criteria.spec.ts` |
| TASK-026 | `GET summary`, `TongHop.xlsx` (COUNTIF/COUNTIFS/MIN/AVERAGE), SCR-06 đầy đủ, `GET llm-usage` | 024 | BR-17 | `cd backend && uv run pytest tests/integration/test_summary.py -q` (TC-23) |
| TASK-027 | Frontend SCR-11 người dùng + nhật ký kiểm toán | 004 | 4 trạng thái UI | `cd frontend && pnpm exec playwright test e2e/admin.spec.ts` (TC-34) |

## M4 — Triển khai production
| ID | Việc | Phụ thuộc | DoD | Lệnh xác minh tự động |
|---|---|---|---|---|
| TASK-028 | Caddyfile (TLS, header bảo mật, `/api` → api, SPA fallback), compose production, script sao lưu `pg_dump` + `data/` có xoay vòng | 002 | docs/15 đủ quy trình | `docker compose -f deploy/docker-compose.yml config -q && caddy validate --config deploy/Caddyfile` |
| TASK-029 | `backend/eval/` (kế thừa spike TASK-000): bộ hồ sơ gán nhãn (ẩn danh, có hồ sơ giả kèm đáp án), `make eval` sinh báo cáo `docs/qa/reports/` kèm chỉ số "giá trị bịa ra" và "được chấp nhận / bị đánh dấu / sai" (DEC-063) | 024 | Đo TC-35 | `make eval EVAL_DRY_RUN=1` |
| TASK-030 | `backend/tests/test_docs_sync.py`: đỏ khi route/bảng/biến env/DEC/TASK có trong code mà docs chưa có | 026 | Chuẩn docs tự giữ | `cd backend && uv run pytest tests/test_docs_sync.py -q` |

Thứ tự đề xuất: TASK-000 và TASK-007 (song song, cần người dùng) → M0 → M1 theo thứ tự bảng (TASK-019 trước TASK-013).

## Tồn đọng (lỗi / lệch code–docs)
- ~~PyMuPDF AGPL~~ — đã chốt DEC-067: repo theo AGPL-3.0 (file `LICENSE`), dùng PyMuPDF. Còn lại: xác nhận pháp chế DEC-057.
- Checkpoint EVALUATE: kết quả trung gian của từng tiêu chí phải lưu để tiến trình bị kill chạy lại không gọi LLM lặp (TASK-024); cân nhắc nhịp gọi chung theo nhà cung cấp khi gặp 429 (TASK-009).
- Ý tưởng sau GĐ1 (từ dự án tham khảo): kiểm độ phủ nghĩa vụ HSMT chưa có tiêu chí (DEC-031); phân loại dữ liệu theo mức nhạy cảm để dữ liệu mật chỉ tới model cục bộ (GĐ2 Ollama).
- Pháp chế xác nhận việc gửi dữ liệu E-HSDT ra nhà cung cấp LLM nước ngoài (DEC-057).
- Chốt model + nhà cung cấp embedding sau TASK-000 (DEC-060).
- Đặt lại mật khẩu thu hồi refresh nhưng access JWT đã cấp còn dùng được tới 15 phút (khoá và đổi vai trò có hiệu lực ngay vì đọc từ DB) — chấp nhận ở GĐ1.
- Seed bộ mẫu "Hàng hóa CNTT — Mẫu 01, 02, 02B" là **khung chung** do Claude soạn (không đọc `File danh gia mau.xlsx`): Admin cần rà và chỉnh theo mẫu thật của đơn vị; chạy `python -m app.scripts.seed_criteria` ở bước triển khai (docs/15). Mẫu 02 đã có khung (DEC-073); Mẫu 02B có khung 2 vị trí (DEC-075).
- TASK-005 đã dựng cả `POST start/submit/approve/return` (qua `state_machine`) và bước CONVERT khi start; TASK-010 chỉ còn worker, `GET steps`, `retry`, và tự chuyển EXPERT_REVIEW (gọi `transition(..., actor=None)`); TASK-014 chỉ còn KQ chuyên gia/evaluations. `services/criteria.clone_template` là bản nhân bản tối thiểu, TASK-012 mở rộng.
- Bộ phối hợp cũ (`handoff/`, `scripts/`, `.agents/`, `AGENTS.md`) còn ở checkout chính, không dùng nữa (DEC-047) — người dùng tự quyết định xoá.
- TASK-010 dựng khung hàng đợi + runner (DEC-068); TASK-011 thêm handler CONVERT/READ_BATCH/OCR_PAGE/EMBED_BATCH; TASK-013 thêm EVALUATE (tạo qua `ChildResolver` của EMBED_BATCH khi `embeds_settled`, mỗi tiêu chí lá Mẫu 01 một bước). Quote được đối chiếu với text trang gốc (output LLM đã restore PII). Mẫu 02 (TASK-022, DEC-073), Mẫu 02B (TASK-024, DEC-075) đã có; tổng hợp thuộc TASK-026; chất lượng model thật chỉ đo bằng `make eval`. Hàm `pipeline.embeds_settled` là điều kiện tạo EVALUATE (BR-08) cho TASK-011/013 dùng.
- TASK-011: handler CONVERT/READ_BATCH/OCR_PAGE/EMBED_BATCH ở `workers/handlers.py`, logic ở `services/ingest.py` (DEC-069). Chưa kiểm LibreOffice thật (máy dev không cài) — test dùng bản giả; cần thử một docx/xlsx thật trong image worker trước khi dùng. RSS 500 trang đo trong tiến trình pytest (≤ 600 MB); số cụm = 63. Tài liệu làm rõ (`EHSDT_CLARIFICATION`) và KB dùng lại cùng handler ở TASK-031/KB.
- TASK-017: Mẫu 01 + LamRo + zip xong (DEC-071); Mẫu 02 thuộc TASK-022, TongHop thuộc TASK-026. TASK-026: summary + TongHop.xlsx + llm-usage xong (DEC-076); SCR-06 thuộc frontend; kiểm tính lại TongHop bằng LibreOffice cũng skip khi không có `soffice`. Kiểm tính lại công thức bằng LibreOffice (TC-21) bị skip ở máy dev không có `soffice` — chạy thử trong image worker.
- TASK-031 (backend): upload làm rõ + `reevaluate` + retry dây chuyền xong (DEC-072; test `test_clarification.py`). Phần UI SCR-04/SCR-05 làm cùng TASK-015/016/018. TC-42 đoạn "ai_result đổi → xoá expert_result" đã phủ ở `test_evaluate.py` (BR-19).
- TASK-020/021: TC-11/39/40 phủ bởi `tests/unit/test_replay.py` + `test_verification.py` + `test_evaluate.py`; TC-18 phủ bởi `test_ingest.py` (docx qua soffice giả, PDF hỏng, thiếu LibreOffice) — không tách `test_convert.py`/`test_evaluate_quantitative.py` riêng. LibreOffice thật chưa chạy trên máy dev (kiểm ở môi trường triển khai).
- TASK-023 (backend): API `/kb/documents`, ingest KB không thuộc gói, chunk Điều/Khoản, phiên bản/SUPERSEDED, `search_knowledge` iterative scan (DEC-074; `test_kb.py`, `test_kb_chunk.py`). Agent tự gọi `search_knowledge` và ghi `legal_refs` (đã có từ TASK-013), không chèn sẵn ngữ cảnh KB vào prompt. SCR-07/SCR-08 làm cùng các task frontend.
- TASK-028: Caddyfile + compose production đã có từ TASK-002, bổ sung `Permissions-Policy`; sao lưu bằng `deploy/backup.sh` (không đặt ở `scripts/` vì thư mục gốc đó bị ignore, DEC-047), test xoay vòng bằng `docker` giả (`tests/unit/test_backup_script.py`). Kiểm `compose config` cần có `deploy/.env` (env_file bắt buộc) — kiểm bằng bản sao tạm của `.env.example`; `caddy validate` chạy qua image `caddy:2-alpine`.
