# CONTEXT — dauthau (AI Bid Evaluation System)

**Là gì:** Hệ thống nội bộ đánh giá E-HSDT theo gói thầu. AI đọc hồ sơ 100–500+ trang, trích xuất có trích dẫn, đề xuất **Đạt / Không đạt / Cần làm rõ** theo tiêu chí; Chuyên viên duyệt, Lãnh đạo duyệt cuối; xuất Excel **Mẫu 01, 02, 02B** cho mỗi nhà thầu cùng bảng **TongHop**. Hệ thống không chấm điểm số (DEC-020).

**Vai trò:** ADMIN · CHUYEN_VIEN (chỉ gói được phân công) · LANH_DAO.

**Stack:** FastAPI + SQLAlchemy async + Alembic + Pydantic v2 + instructor · PostgreSQL 16 + pgvector (bge-m3, 1024 chiều) — đồng thời là hàng đợi (`pipeline_steps`, SKIP LOCKED; không Redis) · PyMuPDF + pdfplumber + LibreOffice (docx/xlsx→PDF) · OpenPyXL · Vite SPA + React Router + TS + Tailwind + Shadcn + react-pdf · docker-compose 4 service có `mem_limit`, Caddy HTTPS phục vụ SPA · LLM OpenAI-compatible: OpenRouter (GĐ1, ZDR + ẩn danh PII) → Ollama (GĐ2) chỉ bằng `.env`.

**Hạ tầng:** VPS 4GB RAM, không GPU. Pipeline đọc cuốn chiếu 8 trang/cụm; hai luồng worker HEAVY (1) / LLM (4).

## Bất biến (không bao giờ vi phạm — mỗi cái có test)
| ID | Bất biến | TC |
|---|---|---|
| INV-1 | LLM không tự tính: mọi phép số học/so sánh số **và ngày** qua tool tính an toàn; code phát lại log tool, lệch → Cần làm rõ | TC-01, TC-11, TC-36, TC-39 |
| INV-2 | Mọi dữ liệu trích xuất có citation `file_name` + `page_number` + `exact_quote` đã xác minh, giá trị input khớp quote; thiếu/lệch → Cần làm rõ | TC-10, TC-13, TC-37, TC-38 |
| INV-3 | Tiền = số nguyên đồng (`bigint`), `Decimal` + ROUND_HALF_UP sau mỗi phép tính; không float | TC-02, TC-04 |
| INV-4 | `audit_logs` chỉ INSERT | TC-05 |
| INV-5 | Gói COMPLETED không sửa được | TC-06 |
| INV-6 | Không nạp toàn bộ PDF vào RAM | TC-09 |
| INV-7 | Chỉ `core/llm_client.py` gọi LLM; không hard-code nhà cung cấp; text gửi đi đã ẩn danh PII | TC-12, TC-46 |
| INV-8 | CHUYEN_VIEN ngoài phân công → 404 | TC-08 |

## Bản đồ docs
01 tổng quan · 02 phân hệ + RBAC · 03 màn hình SCR-01…11 · 04 luồng · 05 kiến trúc · 06 schema · 07 API · 08 tích hợp · 09 quy chuẩn · 10 env + bảo mật · 11 task TASK-001…030 · 12 quy tắc BR-01…18 · 13 test TC-01…35 · **14 quyết định (thắng mọi chỗ mâu thuẫn)** · 15 vận hành.

Mẫu Excel gốc: `File danh gia mau.xlsx` (chứa dữ liệu cá nhân thật — không commit, DEC-019).
