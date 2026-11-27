# 12 — Quy tắc nghiệp vụ

## BR-01 Máy trạng thái gói thầu (DEC-021)
| Từ | Đến | Ai | Guard | Side-effect |
|---|---|---|---|---|
| DRAFT | PROCESSING | A, C(P) | ≥ 1 tài liệu `HSMT` (DEC-049); ≥ 1 nhà thầu; mỗi nhà thầu ≥ 1 file EHSDT; bộ tiêu chí có ≥ 1 tiêu chí không phải GROUP | Khóa bộ tiêu chí (`locked_at`); tạo `pipeline_steps` CONVERT cho HSMT và mọi EHSDT (cùng transaction, worker được đánh thức qua NOTIFY); audit |
| PROCESSING | EXPERT_REVIEW | hệ thống | Mọi bước của gói ở DONE hoặc LOI, kiểm trong cùng transaction tạo/kết thúc bước (BR-08) | audit (actor null) |
| EXPERT_REVIEW | LEADER_REVIEW | C(P) | Mọi `evaluations` của gói có `expert_result` (BR-16); không còn bước PENDING/RUNNING | audit |
| LEADER_REVIEW | COMPLETED | L | — | `completed_at`; khóa dữ liệu (BR-02); audit |
| LEADER_REVIEW | EXPERT_REVIEW | L | `reason` ≥ 10 ký tự | lưu `return_reason`; audit |
Mọi chuyển khác → `409 INVALID_STATE`. Ở EXPERT_REVIEW vẫn cho: chạy lại bước LOI, upload tài liệu làm rõ và đánh giá lại tiêu chí (BR-19); gói giữ EXPERT_REVIEW. Xử lý `expert_result` khi đánh giá lại theo BR-19.

## BR-02 Khóa khi Hoàn tất
`COMPLETED` ⇒ không sửa gói, nhà thầu, tài liệu, tiêu chí, evaluations (API 409 + trigger DB). Chỉ xem và xuất Excel chính thức.

## BR-03 Citation bắt buộc (DEC-009, DEC-051)
- Mỗi `extracted_fields` có giá trị và mỗi input của tool phải có ≥ 1 citation (`file_name`, `page_number`, `exact_quote` ≥ 5 ký tự). Thiếu → `MISSING_CITATION`.
- Mỗi input số/ngày của tool phải **bằng một giá trị parse được** (BR-10) từ `exact_quote` của citation gắn với field đó (so sau khi đổi đơn vị, vd "8,5 tỷ" = 8500000000). Không khớp → `VALUE_NOT_IN_QUOTE`.

## BR-04 Quy tắc Cần làm rõ (DEC-035, DEC-038, DEC-048…052)
`ai_result = CAN_LAM_RO` nếu có **bất kỳ** lý do (ghi vào `uncertain_reasons`):
| Mã lý do | Điều kiện |
|---|---|
| `MISSING_DATA` | Field `required` trong `criteria.params.fields` rỗng (BR-21) |
| `MISSING_CITATION` | Vi phạm BR-03 (thiếu citation) |
| `QUOTE_NOT_FOUND` | Citation không qua BR-05 |
| `VALUE_NOT_IN_QUOTE` | Input tool không khớp giá trị trong `exact_quote` (BR-03) |
| `NUMBER_UNPARSEABLE` | Số không parse được theo BR-10 |
| `DATE_UNPARSEABLE` | Ngày không parse được hoặc mơ hồ theo BR-10 |
| `INPUT_MISMATCH` | Giá trị trích có citation lệch giá trị nhập tay (BR-22) |
| `VISUAL_CHECK_REQUIRED` | Tiêu chí có `requires_visual = true` (DEC-052) |
| `LLM_UNCERTAIN` | LLM trả `UNCERTAIN` |
| `REPLAY_MISMATCH` | BR-06 thất bại |
| `SCHEMA_INVALID` | Output không hợp schema sau 2 lần hỏi lại |
| `STEP_FAILED` | Bước EVALUATE hoặc bước phụ thuộc ở LOI |
Không có lý do nào → `ai_result` = kết luận của Agent (hoặc boolean của `formula`, BR-21) (DAT/KHONG_DAT).

## BR-05 Xác minh trích dẫn (DEC-051)
- Văn bản đối chiếu = **đúng ngữ cảnh đã đưa LLM** cho trang `page_number`: `pages.text` + các bảng trong `pages.tables` đã chuyển thành text, sau khi ẩn danh PII (BR-20).
- Chuẩn hóa cả `exact_quote` và văn bản đối chiếu: Unicode NFC; thay mọi loại gạch ngang (`–—−`) bằng `-` và mọi loại ngoặc kép/nháy bằng `"`/`'`; bỏ soft hyphen (U+00AD) và zero-width; nối từ bị ngắt dòng có gạch nối (`-\n`); bỏ ký tự kẻ bảng `|`; gộp mọi khoảng trắng thành 1 space; bỏ khoảng trắng đầu/cuối; chữ thường.
- Khớp khi quote chuẩn hóa là **chuỗi con chính xác** của văn bản đối chiếu trang `page_number` (hoặc trang đó nối trang kế tiếp nếu đoạn vắt trang). Không so khớp mờ.
- `quote_verified` lưu kết quả; `exact_quote` lưu bản đã hoàn nguyên PII để hiển thị và tô sáng.

## BR-06 Phát lại tool (DEC-038, DEC-049, DEC-050)
Với mỗi evaluation có `kind=QUANTITATIVE` hoặc có tool call:
1. Chạy lại từng `tool_calls.expression` với `inputs` bằng `calc_tool` → `replay_result`; khác `result` → mismatch.
2. Mọi số/ngày xuất hiện trong `calculation_steps[].result` phải bằng một `tool_calls.result`.
3. Bước cuối là phép so sánh trả boolean; `True` ⇔ kết luận DAT.
4. Mỗi biến trong `inputs` khớp một `extracted_fields` có citation và qua BR-03 (`VALUE_NOT_IN_QUOTE` ghi riêng).
5. Tiêu chí QUANTITATIVE không có tool call nào → mismatch.
6. Mọi hằng số trong `expression` phải parse được từ `criteria.requirement` theo BR-10, trừ hằng chuẩn `0, 1, 12, 100, 365` → khác thì mismatch.
7. Tiêu chí có `params.formula`: tool call `origin=FORMULA` phải có `expression` đúng bằng `formula` của tiêu chí tại thời điểm đánh giá.
`replay_ok = (không mismatch)`.

## BR-07 Tool tính (DEC-037, DEC-048)
Theo docs/05 mục Tool tính toán an toàn. Hàm ngày:
| Hàm | Ý nghĩa |
|---|---|
| `date(y, m, d)` | Tạo ngày |
| `days_between(a, b)` | Số ngày `b − a` (có dấu) |
| `add_days(d, n)` | Cộng/trừ ngày |
| `add_months(d, n)`, `add_years(d, n)` | Cộng/trừ tháng/năm; ngày vượt cuối tháng kẹp về ngày cuối tháng (31/01 + 1 tháng = 28/02 hoặc 29/02) |
| `years_between(a, b)` | Số năm **tròn** từ `a` đến `b` (chưa đủ năm thì không tính) |
Biểu thức không hợp lệ hoặc sai kiểu → tool trả lỗi cho Agent (Agent được thử lại trong giới hạn `AGENT_MAX_STEPS`), không ném exception ra ngoài.

## BR-07b Tool đọc của Agent (DEC-070)
| Tool | Vào → ra | Lỗi |
|---|---|---|
| `read_page(file_id, page)` | nguyên văn trang (đã cắt ≤ `EVAL_CONTEXT_MAX_CHARS`/4 ký tự) + `text_source` | `OUT_OF_SCOPE`, `PAGE_NOT_FOUND` |
| `list_documents()` | `[{file_id, name, kind, page_count}]` của nhà thầu đang chấm, E-HSMT, tài liệu làm rõ | — |
| `parse_value(text, type)` | `type` ∈ `money|number|percent|date` → chuỗi chuẩn như `calculate.inputs` (BR-10) | `PARSE_FAILED` |
| `search_knowledge(query)` | ≤ `RETRIEVAL_TOP_K` đoạn KB ACTIVE kèm tên tài liệu + trang | — |
Quy tắc: chỉ đọc, tất định, không mạng, không ghi DB; chỉ thấy phạm vi DEC-056 (ngoài phạm vi → `OUT_OF_SCOPE`, không lộ file của gói/nhà thầu khác). Kết quả tool đọc **không thay** citation: BR-03/BR-05 vẫn hậu kiểm trên trang thật. Không ghi `tool_calls`; mỗi lần gọi tính vào `AGENT_MAX_STEPS`; log chỉ gồm tên tool và độ dài, không nội dung. Lỗi tool trả cho Agent như BR-07.

## BR-08 Bước pipeline & hàng đợi (DEC-039, DEC-054, DEC-055)
- Khóa duy nhất `(step_type, step_key)`; chạy lại bước DONE là no-op. Chạy lại = đặt bản ghi về PENDING, không tạo bản ghi mới.
- Mỗi bước thuộc một `queue`: `HEAVY` (CONVERT, READ_BATCH, EXPORT) hoặc `LLM` (OCR_PAGE, EMBED_BATCH, EVALUATE); số bước RUNNING đồng thời mỗi luồng ≤ `HEAVY_CONCURRENCY` / `LLM_CONCURRENCY`.
- Bước con được tạo **trong cùng transaction** với việc đánh dấu bước cha DONE; EVALUATE của nhà thầu chỉ được tạo khi mọi EMBED_BATCH của mọi tài liệu của nhà thầu và của HSMT đã DONE hoặc LOI.
- Lỗi tạm thời (timeout, 429, 5xx, lỗi mạng): retry 3 lần, `run_after` lùi 2 s / 8 s / 32 s; hết → LOI + `last_error`.
- Lỗi tất định (file hỏng, PDF có mật khẩu, LibreOffice lỗi, Vision trả rỗng): LOI ngay.
- Bước RUNNING có `heartbeat_at` cũ hơn `STEP_STALE_MIN` (worker chết) → LOI.
- Retry thủ công: chỉ bước LOI; đặt PENDING, `attempts=0`, rồi chạy lại theo dây chuyền (BR-19).

## BR-09 Bộ nhớ (DEC-005)
Không đọc toàn bộ PDF vào RAM: không `doc.tobytes()`, không list text toàn bộ trang; mỗi cụm `PDF_BATCH_PAGES` trang. Đỉnh RSS worker khi ingest PDF 500 trang ≤ 600 MB (TC-09).

## BR-10 Số và ngày kiểu Việt Nam (DEC-036, DEC-048)
- `1.234.567` → 1234567; `723.967.659.425,6666` → Decimal `723967659425.6666`; `1,234,567` (kiểu Anh, ≥ 2 dấu phẩy) → 1234567; bỏ `VND`, `đồng`, `đ`, khoảng trắng.
- Có cả `.` và `,`: dấu xuất hiện **sau cùng** là thập phân.
- Một dấu `.` duy nhất với đúng 3 chữ số sau → nghìn; ngược lại → không parse được (`NUMBER_UNPARSEABLE`), không đoán.
- Chữ "tỷ", "triệu" → nhân 10^9, 10^6.
- Phần trăm: `1,5%` → `Decimal('1.5')` kiểu `percent`.
- Ngày: `dd/mm/yyyy`, `dd-mm-yyyy`, `dd.mm.yyyy` (ngày, tháng 1–2 chữ số; năm 4 chữ số), "ngày 12 tháng 3 năm 2025". Thiếu năm, năm 2 chữ số, ngày không tồn tại, hoặc thứ tự `mm/dd` → `DATE_UNPARSEABLE`, không đoán.
- Tiền: `round_vnd` = Decimal quantize(1, ROUND_HALF_UP) sau **mỗi** phép tính tiền.

## BR-11 KẾT LUẬN từng mẫu
- KẾT LUẬN tự động = `KHÔNG ĐẠT` nếu có tiêu chí `mandatory` với `ai_result=KHONG_DAT`; ngược lại `CẦN LÀM RÕ` nếu có `CAN_LAM_RO`; ngược lại `ĐẠT`.
- KẾT LUẬN chuyên gia = `KHÔNG ĐẠT` nếu có tiêu chí `mandatory` với `expert_result=KHONG_DAT`; ngược lại `ĐẠT`.
- Tiêu chí `GROUP` (vd 2.1) không đánh giá trực tiếp; KQ hiển thị = tổng hợp con theo cùng quy tắc.
- Tính bằng code (backend) và bằng công thức Excel (BR-13) — hai kết quả phải khớp (TC-21).

## BR-12 Kho tri thức (DEC-013, DEC-041)
- Chunk theo ranh giới "Điều N." / "Khoản"/ đánh số `1.` `a)`; chunk > 1500 ký tự cắt theo câu, chồng 150 ký tự; `meta = {article, clause}`; `chunks.scope='KB'`.
- Upload cùng `doc_key` → `version+1`, bản mới ACTIVE, bản cũ SUPERSEDED (cùng transaction).
- RAG chỉ truy xuất chunk của bản ACTIVE (HNSW + `hnsw.iterative_scan`, DEC-056).

## BR-13 Xuất Excel (DEC-014, DEC-018, DEC-053)
- Bố cục theo `File danh gia mau.xlsx`: tiêu đề, dòng "Số / Hà Nội, ngày…", header 2 tầng, ô gộp, đánh dấu `x`/`-` ở cột Đạt/Không đạt cho cả "KQ tự động" và "KQ chuyên gia", cột nhận xét, dòng KẾT LUẬN.
- Cột "KQ tự động": `x` vào Đạt hoặc Không đạt; CAN_LAM_RO → cả hai `-` và ô tô vàng + ghi "Cần làm rõ" ở nhận xét hệ thống (thêm cột "Lý do/Trích dẫn hệ thống" ngay trước cột nhận xét chuyên gia, gồm lý do AI + `file — tr. N`).
- KẾT LUẬN dùng **công thức Excel**, vd Mẫu 01: `=IF(COUNTIF(F5:F14,"x")>0,"KHÔNG ĐẠT","ĐẠT")` trên các dòng mandatory.
- Mẫu 02: bảng hợp đồng tương tự + giá trị (ô số định dạng `#,##0`), tổng giá trị bằng `=SUM()`.
- Mẫu 02B: mỗi vị trí → bảng thông tin nhân sự + bảng quá trình công tác (giá trị PII đã hoàn nguyên).
- TongHop.xlsx: mỗi dòng một nhà thầu: tên, MST, giá dự thầu (số, lấy giá trích có citation — BR-22), KẾT LUẬN Mẫu 01/02/02B (tham chiếu giá trị), `=COUNTIF` số Không đạt/Cần làm rõ, cột "Hợp lệ & đáp ứng" `=IF(AND(...="ĐẠT"),"ĐẠT","KHÔNG ĐẠT")`, cột Xếp hạng giá `=IF(<đáp ứng>="ĐẠT",COUNTIFS(<đáp ứng>,"ĐẠT",<giá>,"<"&<giá dòng>)+1,"")` (giá thấp nhất hạng 1), dòng cuối `=MIN`/`=AVERAGE` giá các nhà thầu đáp ứng.
- `LamRo_<NT>.xlsx` (mỗi nhà thầu có ít nhất 1 tiêu chí `CAN_LAM_RO`): STT, mẫu, mã + tên tiêu chí, yêu cầu, mã lý do + diễn giải tiếng Việt, `file — tr. N` liên quan, cột trống "Nội dung đề nghị làm rõ" cho chuyên viên điền. Không dùng LLM soạn văn bản.
- Trước COMPLETED: tiêu đề có "(BẢN NHÁP)"; tên zip `<mã gói>_<yyyymmdd-hhmm>[_NHAP].zip`.

## BR-14 Màu
Đạt `#C6EFCE`/chữ `#006100`; Không đạt `#FFC7CE`/`#9C0006`; Cần làm rõ `#FFEB9C`/`#9C5700`; viền mảnh toàn bảng.

## BR-15 Bộ tiêu chí (DEC-031)
Tạo gói = nhân bản sâu bộ mẫu (`source_set_id`, gồm `params`, `requires_visual`); sửa bộ mẫu sau đó không ảnh hưởng gói. Bộ của gói khóa khi rời DRAFT.

## BR-16 KQ chuyên gia (DEC-040)
Chỉ ở EXPERT_REVIEW, chỉ C(P). `expert_result ≠ ai_result` (kể cả khi `ai_result = CAN_LAM_RO`) ⇒ `expert_comment` bắt buộc ≥ 10 ký tự (`422 COMMENT_REQUIRED`). Không ghi đè cột AI. Mỗi lần ghi → audit `EXPERT_RESULT_SET` (before/after); ghi KQ chuyên gia đặt `ai_changed=false`.

## BR-17 Tổng hợp so sánh
Bảng SCR-06/TongHop: thứ tự theo xếp hạng giá (BR-13) — chỉ xếp hạng nhà thầu "đáp ứng" (cả 3 mẫu KẾT LUẬN chuyên gia ĐẠT); không có điểm số (DEC-020). So sánh giá bằng code `int`, không LLM.

## BR-18 Phạm vi dữ liệu (DEC-017)
Mọi truy vấn gói/nhà thầu/tài liệu/evaluation của CHUYEN_VIEN lọc theo `package_assignments`; ngoài phạm vi → 404.

## BR-19 Làm rõ E-HSDT & chạy lại theo dây chuyền (DEC-053)
- Chỉ ở EXPERT_REVIEW, A hoặc C(P): upload `kind=EHSDT_CLARIFICATION` cho một nhà thầu; `clarification_round` = đợt lớn nhất hiện có + 1 (hoặc bằng đợt đang mở nếu upload nhiều file cùng đợt); audit `CLARIFICATION_UPLOADED`. Tạo bước CONVERT cho file → ingest như E-HSDT.
- Đánh giá lại: `POST …/reevaluate {criterion_ids}` đặt EVALUATE của các tiêu chí đó về PENDING (chạy sau khi ingest tài liệu làm rõ của nhà thầu xong); audit `REEVALUATE_REQUESTED`.
- Chạy lại dây chuyền: CONVERT/READ_BATCH/OCR_PAGE của một file được đặt về PENDING ⇒ EMBED_BATCH của file đó và EVALUATE **mọi tiêu chí** của nhà thầu (với HSMT: mọi nhà thầu) cũng về PENDING.
- Sau khi EVALUATE chạy lại xong: `ai_result` mới **bằng** cũ ⇒ giữ `expert_result`/`expert_comment`; **khác** ⇒ xoá `expert_result`, `expert_comment`, `reviewed_*`; đặt `ai_changed=true`; audit `AI_RESULT_CHANGED` (before/after).

## BR-20 Ẩn danh PII khi gửi LLM (DEC-057)
- Bật bằng `PII_REDACTION=true` (mặc định true ở production). Áp trong `core/llm_client.py` cho mọi lời gọi chat; embedding cũng dùng text đã ẩn danh.
- Nhận diện: CCCD/CMND (12 hoặc 9 chữ số) và SĐT (10 chữ số bắt đầu `0`, hoặc `+84`) khi có từ khoá ngữ cảnh trong 30 ký tự trước (`CCCD`, `CMND`, `căn cước`, `chứng minh`, `ĐT`, `SĐT`, `điện thoại`, `Tel`, `Mobile`, `di động`) hoặc khi SĐT có dạng nhóm `0xxx xxx xxx` / `0xxx.xxx.xxx`; email theo mẫu chuẩn. **Không che MST** (từ khoá `MST`, `mã số thuế`, `mã số doanh nghiệp`).
- Token ổn định theo gói: cùng giá trị → cùng token (`[CCCD_3]`, `[SDT_1]`, `[EMAIL_2]`), lưu `pii_tokens`.
- Output LLM: hoàn nguyên token trước khi lưu `extracted_fields`, `citations.exact_quote`, `ai_reason`. Token lạ (không có trong bảng) → giữ nguyên chuỗi token và thêm `LLM_UNCERTAIN`.
- Không áp cho ảnh gửi Vision (rủi ro chấp nhận, DEC-057).

## BR-21 Tham số tiêu chí (DEC-050)
- `criteria.params` tuỳ chọn; khi có, Agent nhận danh sách `fields` (key, label, type) và phải trả `extracted_fields[key]` kèm citation cho từng field.
- Field `required` không có giá trị → `MISSING_DATA`.
- Có `formula`: code chạy formula bằng `calc_tool` với input là các field đã parse (BR-10) → tool call `origin=FORMULA`; kết luận = boolean của formula; LLM không được tự kết luận DAT/KHONG_DAT cho tiêu chí này (kết luận của LLM bị bỏ qua, chỉ dùng `UNCERTAIN`).
- Không có formula: theo DEC-037 (Agent tự lập biểu thức).
- Sửa `params` chỉ khi bộ tiêu chí chưa khoá (BR-15).

## BR-22 Giá trị tham chiếu có citation (DEC-049)
- Mốc thời gian dùng trong tính toán (ngày đóng thầu, thời hạn hiệu lực yêu cầu…) phải trích từ E-HSMT kèm citation như mọi input khác; `packages.closing_date` chỉ để hiển thị.
- Giá dự thầu: trích từ Đơn dự thầu trong E-HSDT kèm citation (field chuẩn `gia_du_thau`); dùng giá trích cho TongHop/xếp hạng.
- Đối chiếu: giá trích ≠ `bidders.bid_price_vnd` (khi có nhập), hoặc ngày đóng thầu trích từ E-HSMT ≠ `packages.closing_date` ⇒ mọi evaluation dùng giá trị đó thêm `INPUT_MISMATCH`.
