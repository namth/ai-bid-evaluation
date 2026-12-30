# 15 — Vận hành

## Môi trường
| Môi trường | Nơi chạy | Compose | Ghi chú |
|---|---|---|---|
| dev | máy lập trình | `deploy/docker-compose.yml` + `deploy/docker-compose.dev.yml` (hot reload backend, cổng chỉ trên localhost; không đặt tên `override` để production không tự nạp); frontend `pnpm dev` (Vite, cổng 5173) proxy `/api` | LLM OpenRouter hoặc fake |
| test | máy lập trình / CI | `deploy/docker-compose.test.yml` | Postgres `localhost:55432`, LLM fake |
| chạy thử (chưa có frontend) | VPS bất kỳ | `deploy/docker-compose.yml` + `deploy/docker-compose.nocaddy.yml`, chỉ `up postgres api worker` | Không Caddy; API ở `127.0.0.1:8000`, xem qua `ssh -L 8000:localhost:8000`; `APP_ENV=development` để có `/api/v1/docs`; `.env` vẫn cần `DOMAIN`/`ACME_EMAIL` giả vì compose kiểm cả service caddy |
| production | VPS 4GB (DEC-004) | `deploy/docker-compose.yml` | Caddy HTTPS (DEC-032) |
| production sau Cloudflare Tunnel | VPS không mở 80/443 | `deploy/docker-compose.yml` + `deploy/docker-compose.tunnel.yml` | DEC-079: cloudflared trên máy chủ trỏ `http://localhost:8000`; Caddy chỉ nghe `127.0.0.1:8000`; `APP_ENV=production`, `CORS_ORIGINS=` rỗng |

## Triển khai lần đầu
1. VPS Ubuntu LTS, cài Docker + compose plugin; firewall chỉ mở 22, 80, 443; bật swap 2GB (đệm khi LibreOffice convert).
2. Trỏ DNS `DOMAIN` về VPS.
3. `cp deploy/.env.example deploy/.env`, điền giá trị thật (không commit); production đặt `LLM_EXTRA_BODY_JSON` bật ZDR và `PII_REDACTION=true` (DEC-057); `POSTGRES_PASSWORD` là mật khẩu DB duy nhất cần đặt (compose tự ghép `DATABASE_URL`).
   `mkdir -p data && sudo chown 10001:10001 data` (api/worker chạy với uid 10001, ghi `data/uploads`, `data/exports`).
4. `docker compose -f deploy/docker-compose.yml up -d --build` (image caddy tự build SPA).
5. `docker compose exec api alembic upgrade head` (dùng `MIGRATION_DATABASE_URL` — role chủ sở hữu; role `dauthau_app` đã được `deploy/initdb/` tạo khi khởi tạo volume, DEC-061).
6. `docker compose exec api python -m app.scripts.bootstrap_admin` (đọc `BOOTSTRAP_ADMIN_*`, chạy một lần, sau đó xóa biến khỏi `.env`).
   Tuỳ chọn: `docker compose exec api python -m app.scripts.seed_criteria` tạo bộ mẫu "Hàng hóa CNTT — Mẫu 01, 02, 02B" (chạy lại an toàn; Admin rà nội dung trước khi dùng thật).
7. Kiểm tra `https://<DOMAIN>/api/v1/health`.

### Biến thể Cloudflare Tunnel (DEC-079)
Bỏ bước 2 (DNS do Cloudflare quản lý qua tunnel) và không cần mở 80/443. Cài cloudflared trên máy chủ (gói Debian/Ubuntu, chạy dịch vụ systemd), public hostname `DOMAIN` → `http://localhost:8000`. Mọi lệnh compose thêm `-f deploy/docker-compose.tunnel.yml`; kiểm tra tại máy chủ `curl -H "Host: <DOMAIN>" localhost:8000/api/v1/health`, rồi `https://<DOMAIN>`. Đổi từ chế độ chạy thử (`nocaddy`) sang: `down` các service cũ (giữ volume), sửa `.env` (`APP_ENV=production`, `CORS_ORIGINS=`), `up -d --build`.

## Cập nhật phiên bản
`git pull` → `docker compose build` → `docker compose run --rm api alembic upgrade head` → `docker compose up -d`. Migration phá vỡ tương thích phải ghi ở Nhật ký phát hành kèm bước tay.

## Migration chạy tay
_(chưa có)_

## Role DB (DEC-061)
Volume Postgres đã có từ trước (initdb không chạy lại) → tạo role ứng dụng một lần rồi chạy migration:
```bash
docker compose -f deploy/docker-compose.yml exec postgres psql -U dauthau -d dauthau -v pw="$APP_DB_PASSWORD" -c "CREATE ROLE dauthau_app LOGIN PASSWORD :'pw'"
```
Đổi mật khẩu app: `ALTER ROLE dauthau_app PASSWORD …` rồi sửa `APP_DB_PASSWORD` trong `deploy/.env`, `docker compose up -d api worker`.

## Cấu hình sau deploy
- Admin upload văn bản Kho tri thức (Luật Đấu thầu, Nghị định hướng dẫn, quy định nội bộ).
- Admin tạo bộ tiêu chí mẫu (hoặc dùng seed "Hàng hóa CNTT").
- Kiểm tra `EMBEDDING_DIM` khớp model (worker tự dừng nếu sai — TC-25).
- Theo dõi chi phí LLM theo gói qua `GET /api/v1/packages/{id}/llm-usage` (DEC-059).

## Sao lưu / Khôi phục
- Script `deploy/backup.sh` (chạy từ gốc repo trên VPS): `pg_dump -Fc` qua container postgres → `/backup/db/daily/dauthau-YYYYMMDD.dump` (ghi file `.part`, kiểm `pg_restore --list` rồi mới đổi tên — dump hỏng không ghi đè bản tốt, script thoát 1); Chủ nhật sao thêm vào `/backup/db/weekly/`; giữ 7 bản ngày + 4 bản tuần; `rsync -a --delete data/` → `/backup/data/`; dọn `data/exports` file > 30 ngày. Đổi nơi lưu/số bản bằng biến `BACKUP_DIR`, `KEEP_DAILY`, `KEEP_WEEKLY`, `EXPORT_MAX_DAYS`.
- Cron (root hoặc user trong nhóm docker), file mode 600:
  ```cron
  0 2 * * * cd /opt/dauthau && deploy/backup.sh >> /var/log/dauthau-backup.log 2>&1
  ```
  Khuyến nghị đồng bộ thêm `/backup` ra ngoài VPS (rclone/rsync sang máy khác); kiểm log hằng tuần.
- Khôi phục:
  ```bash
  docker compose -f deploy/docker-compose.yml stop api worker
  docker compose -f deploy/docker-compose.yml exec -T postgres pg_restore -U dauthau -d dauthau --clean --if-exists < /backup/db/daily/dauthau-YYYYMMDD.dump
  rsync -a --delete /backup/data/ data/
  docker compose -f deploy/docker-compose.yml up -d api worker
  ```
  Diễn tập khôi phục trên máy khác ít nhất mỗi quý.
- Theo dõi đĩa: API trả 507 khi trống < `DISK_MIN_FREE_GB`.

## Rollback
Checkout tag trước → build → nếu migration mới có downgrade an toàn thì `alembic downgrade -1`, nếu không thì khôi phục bản sao lưu trước khi deploy.

## Chuyển GĐ2 (Ollama)
Xem docs/08 mục "Chuyển GĐ2". Không cần embed lại KB nếu vẫn bge-m3 (DEC-026).

## Nhật ký phát hành
| Ngày | Phiên bản | Nội dung | Bước tay |
|---|---|---|---|
| 2026-12-29 | GĐ1 + frontend | SPA SCR-01…11 (DEC-078), chạy công khai qua Cloudflare Tunnel (DEC-079) | Chuyển từ `nocaddy` sang lớp phủ tunnel; `APP_ENV=production` |

## Sự cố thường gặp
| Triệu chứng | Nguyên nhân | Xử lý |
|---|---|---|
| Worker bị OOM kill | LibreOffice convert file lớn | Kiểm swap; giảm `PDF_BATCH_PAGES`; giữ `HEAVY_CONCURRENCY=1` |
| Nhiều bước LOI với 429 | Hạn mức OpenRouter | Hạ `LLM_CONCURRENCY` (vd 2), chờ, bấm Chạy lại bước; cân nhắc model/nhà cung cấp khác qua `.env` |
| Bước RUNNING mãi | Worker chết giữa chừng | Sau `STEP_STALE_MIN` phút bước tự chuyển LOI (BR-08) → Chạy lại; kiểm `/health` trường `worker` |
| Nhiều tiêu chí `QUOTE_NOT_FOUND` | Trang scan OCR kém | Tăng `OCR_DPI` lên 200, chạy lại bước OCR |
