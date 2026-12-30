# 03 — Màn hình & UI

Thiết kế bằng prototype HTML tĩnh trong `prototype/` trước khi code frontend Vite SPA (DEC-023, DEC-058). UI tiếng Việt, Shadcn/UI, desktop-first (≥ 1280px; SCR-05 cần ≥ 1440px để chia đôi thoải mái).

## Kiểm kê màn hình
| ID | Tên | Route | Vai trò | Design | Code | DoD |
|---|---|---|---|---|---|---|
| SCR-01 | Đăng nhập | `/login` | Tất cả | — | Có | Đăng nhập đúng → `/packages`; sai → lỗi chung "Email hoặc mật khẩu không đúng"; bị khóa 429 hiển thị thời gian chờ |
| SCR-02 | Danh sách gói thầu | `/packages` | Tất cả (CV: P) | — | Có | Lọc theo trạng thái, tìm theo mã/tên, phân trang 20; badge trạng thái |
| SCR-03 | Tạo/sửa gói thầu | `/packages/new`, `/packages/[id]/edit` | ADMIN, CV | — | Có | Form mã, tên, ngày đóng thầu, chọn bộ tiêu chí mẫu để nhân bản, upload E-HSMT (bắt buộc trước khi xử lý, DEC-049); chỉ sửa khi Nháp |
| SCR-04 | Chi tiết gói thầu | `/packages/[id]` | Tất cả (CV: P) | — | Có | Danh sách nhà thầu (giá dự thầu nhập tay + giá trích, cảnh báo lệch) + upload E-HSDT; ở Chờ chuyên viên duyệt: upload tài liệu làm rõ theo đợt + chọn tiêu chí đánh giá lại (BR-19); bảng tiến độ bước pipeline (polling 5s) + nút Chạy lại bước LOI; nút Bắt đầu xử lý AI (khoá khi thiếu E-HSMT) / Gửi lãnh đạo |
| SCR-05 | Duyệt chia đôi | `/packages/[id]/bidders/[bidderId]/review` | Tất cả (ghi: CV P) | — | Có | Trái: PDF viewer; phải: tab Mẫu 01/02/02B; click tiêu chí/citation → viewer nhảy đúng file + trang và tô sáng `exact_quote`; hiển thị `calculation_steps` + kết quả phát lại; citation từ trang scan có nhãn "từ OCR" + panel text OCR cạnh ảnh trang (tô sáng trong panel, DEC-052); tiêu chí `requires_visual` hiện danh sách trang ứng viên; nhãn "KQ AI đã thay đổi" khi `ai_changed`; chọn KQ chuyên gia + nhận xét, lưu tự động |
| SCR-06 | Tổng hợp & xuất | `/packages/[id]/summary` | Tất cả (CV: P) | — | Có | Bảng so sánh nhà thầu (giá dự thầu, KẾT LUẬN từng mẫu, số tiêu chí Không đạt/Cần làm rõ); Lãnh đạo: Duyệt / Trả về (lý do bắt buộc); nút Xuất Excel (zip, gồm `LamRo_<NT>.xlsx`) |
| SCR-07 | Kho tri thức | `/kb` | Tất cả (ghi: ADMIN) | — | Có | Danh sách văn bản (tên, loại, phiên bản, ngày hiệu lực, trạng thái); upload; thay bản mới |
| SCR-08 | Chi tiết văn bản KB | `/kb/[id]` | Tất cả | — | Có | Metadata, danh sách chunk theo Điều/Khoản, trạng thái embedding, các phiên bản cũ |
| SCR-09 | Danh sách bộ tiêu chí | `/criteria-sets` | ADMIN (xem: CV) | — | Có | Bộ mẫu; nhân bản bộ mẫu |
| SCR-10 | Soạn bộ tiêu chí | `/criteria-sets/[id]` | ADMIN (bộ mẫu), CV P (bộ của gói khi Nháp) | — | Có | Cây tiêu chí theo 3 mẫu: mã STT, tiêu đề, yêu cầu ngôn ngữ tự nhiên, loại, bắt buộc, cờ "cần kiểm bằng mắt"; soạn `params` (danh sách trường: key, nhãn, kiểu, bắt buộc + công thức tuỳ chọn, kiểm cú pháp bằng API); kéo thả thứ tự |
| SCR-12 | Sổ tay nhà thầu (kiểu NotebookLM) | `/packages/[id]/bidders/[bidderId]` | Tất cả (CV: P) | — | Có | 3 cột (DEC-080): trái — tài liệu đã tải của nhà thầu + E-HSMT, bấm mở PDF; giữa — khung chat hỏi AI về nhà thầu, câu trả lời kèm trích dẫn bấm được (nhãn đã/chưa xác minh), luồng riêng mỗi người, nút xoá luồng; phải — KQ AI theo tab Mẫu 01/02/02B (KQ AI, KQ chuyên gia, dữ liệu trích xuất, trích dẫn) và các bản xuất Excel của gói (tải về). Chỉ xem: chat không đổi kết quả; link sang SCR-05 để duyệt |
| SCR-11 | Quản trị | `/admin/users`, `/admin/audit` | ADMIN | — | Có | Tạo/khóa người dùng, đổi vai trò, phân công gói; nhật ký lọc theo người/thực thể/ngày |

Code: `frontend/src/routes/` (DEC-078). Design "—" = bỏ prototype TASK-007, giao diện dựng thẳng theo bảng này. Lệch so với cột DoD: SCR-04 chưa có "giá trích, cảnh báo lệch" (API chưa trả giá trích theo nhà thầu); SCR-10 đổi thứ tự bằng nút lên/xuống thay kéo thả, cú pháp công thức kiểm khi lưu (`PUT` trả lỗi theo dòng) thay API kiểm riêng.

## Điều hướng
```
/login → /packages ─┬─ /packages/new
                    └─ /packages/[id] ─┬─ /edit
                                       ├─ /bidders/[bidderId]          (SCR-12)
                                       ├─ /bidders/[bidderId]/review   (SCR-05)
                                       └─ /summary                      (SCR-06)
Thanh bên: Gói thầu · Kho tri thức · Bộ tiêu chí · Quản trị (chỉ ADMIN)
```

## Bốn trạng thái UI (bắt buộc cho mọi màn danh sách/chi tiết)
| Trạng thái | Quy ước |
|---|---|
| Empty | Minh họa + câu hướng dẫn + nút hành động chính (vd "Chưa có gói thầu — Tạo gói thầu") |
| Skeleton loading | Shadcn `Skeleton` đúng bố cục; không spinner toàn trang |
| Success | Dữ liệu; toast xanh sau thao tác ghi |
| Validation error | Lỗi dưới từng trường (zod, khớp `error.details` từ API); lỗi hệ thống = toast đỏ kèm mã lỗi |

## Màu kết quả (đồng bộ với Excel, docs/12 BR-14)
Đạt = xanh lá; Không đạt = đỏ; Cần làm rõ = vàng/cam; Chưa đánh giá = xám.

## Quy tắc validate form
| Trường | Quy tắc |
|---|---|
| Email | định dạng email, ≤ 255 ký tự, duy nhất |
| Mật khẩu | ≥ 12 ký tự |
| Mã gói thầu | bắt buộc, ≤ 50 ký tự, `[A-Za-z0-9._/-]`, duy nhất |
| Tên gói thầu | bắt buộc, ≤ 500 ký tự |
| Ngày đóng thầu | bắt buộc, ngày hợp lệ |
| Tên nhà thầu | bắt buộc, ≤ 500 ký tự; MST tùy chọn 10 hoặc 13 số (duy nhất trong gói nếu có) |
| Giá dự thầu | tùy chọn, số nguyên đồng ≥ 0 (nhập dạng `1.234.567`) |
| File upload | `.pdf`, `.docx`, `.xlsx`; ≤ 200 MB/file |
| Tiêu chí | mã STT bắt buộc, yêu cầu ≥ 10 ký tự |
| Nhận xét chuyên gia | bắt buộc khi KQ chuyên gia khác KQ AI (DEC-040) |
| Lý do trả về | bắt buộc, ≥ 10 ký tự |
