#!/bin/sh
# Tạo role ứng dụng (DEC-061) khi Postgres khởi tạo volume lần đầu (docker-entrypoint-initdb.d).
# Role chủ sở hữu là POSTGRES_USER; quyền trên từng bảng do migration Alembic cấp.
# Volume đã có sẵn → chạy tay: docs/15 mục "Role DB".
set -eu
: "${APP_DB_PASSWORD:?Cần APP_DB_PASSWORD}"
APP_DB_USER="${APP_DB_USER:-dauthau_app}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_user="$APP_DB_USER" -v app_pw="$APP_DB_PASSWORD" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
GRANT CONNECT ON DATABASE :"db" TO :"app_user";
SQL
