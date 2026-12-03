#!/usr/bin/env bash
# Sao lưu hằng ngày (docs/15): pg_dump -Fc + rsync data/, giữ KEEP_DAILY bản ngày + KEEP_WEEKLY bản tuần.
# Chạy từ gốc repo trên VPS, vd cron:  0 2 * * * cd /opt/dauthau && deploy/backup.sh >> /var/log/dauthau-backup.log 2>&1
# Biến (tuỳ chọn): BACKUP_DIR=/backup DATA_DIR=data COMPOSE_FILE=deploy/docker-compose.yml
#                  KEEP_DAILY=7 KEEP_WEEKLY=4 EXPORT_MAX_DAYS=30
#                  BACKUP_TODAY=YYYYMMDD BACKUP_WEEKDAY=1..7 (chỉ để test; 7 = Chủ nhật → tạo bản tuần)
set -euo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-/backup}"
DATA_DIR="${DATA_DIR:-data}"
COMPOSE_FILE="${COMPOSE_FILE:-deploy/docker-compose.yml}"
KEEP_DAILY="${KEEP_DAILY:-7}"
KEEP_WEEKLY="${KEEP_WEEKLY:-4}"
EXPORT_MAX_DAYS="${EXPORT_MAX_DAYS:-30}"
TODAY="${BACKUP_TODAY:-$(date +%Y%m%d)}"
WEEKDAY="${BACKUP_WEEKDAY:-$(date +%u)}"

log() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$*"; }

# Giữ lại N file mới nhất (tên chứa ngày nên sắp theo tên = theo thời gian), xoá phần còn lại.
rotate() {
	local dir="$1" keep="$2"
	local files=()
	while IFS= read -r f; do files+=("$f"); done < <(find "$dir" -maxdepth 1 -type f -name 'dauthau-*.dump' | sort -r)
	local i
	for ((i = keep; i < ${#files[@]}; i++)); do
		rm -f -- "${files[$i]}"
		log "xoá bản cũ ${files[$i]}"
	done
}

mkdir -p "$BACKUP_DIR/db/daily" "$BACKUP_DIR/db/weekly" "$BACKUP_DIR/data"

target="$BACKUP_DIR/db/daily/dauthau-$TODAY.dump"
tmp="$target.part"
log "pg_dump → $target"
docker compose -f "$COMPOSE_FILE" exec -T postgres pg_dump -U dauthau -d dauthau -Fc >"$tmp"
# Bản dump phải đọc được mục lục, nếu không coi là hỏng (không ghi đè bản tốt hôm trước)
if [[ ! -s "$tmp" ]] || ! docker compose -f "$COMPOSE_FILE" exec -T postgres pg_restore --list <"$tmp" >/dev/null; then
	rm -f -- "$tmp"
	log "LỖI: bản dump rỗng hoặc hỏng"
	exit 1
fi
mv -- "$tmp" "$target"

if [[ "$WEEKDAY" == "7" ]]; then
	cp -- "$target" "$BACKUP_DIR/db/weekly/dauthau-$TODAY.dump"
	log "bản tuần dauthau-$TODAY.dump"
fi
rotate "$BACKUP_DIR/db/daily" "$KEEP_DAILY"
rotate "$BACKUP_DIR/db/weekly" "$KEEP_WEEKLY"

if [[ -d "$DATA_DIR" ]]; then
	log "rsync $DATA_DIR/ → $BACKUP_DIR/data/"
	rsync -a --delete -- "$DATA_DIR/" "$BACKUP_DIR/data/"
	# Bản xuất báo cáo tạo lại được → dọn file cũ (docs/15)
	if [[ -d "$DATA_DIR/exports" ]]; then
		find "$DATA_DIR/exports" -type f -mtime +"$EXPORT_MAX_DAYS" -delete
	fi
else
	log "bỏ qua rsync: không có $DATA_DIR"
fi
log "xong"
