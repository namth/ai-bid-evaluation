# Lệnh chuẩn (CLAUDE.md, docs/11). Chạy từ gốc repo.
UV ?= uv
BACKEND := backend
FRONTEND := frontend

.PHONY: lint lint-backend lint-frontend test test-unit e2e eval

lint: lint-backend lint-frontend

lint-backend:
	cd $(BACKEND) && $(UV) run ruff check . && $(UV) run ruff format --check . && $(UV) run mypy
	git ls-files -z | xargs -0 python3 -I tools/check_data_files.py

lint-frontend:
	@if [ -f $(FRONTEND)/package.json ]; then cd $(FRONTEND) && pnpm lint && pnpm tsc --noEmit; \
	else echo "(chưa có frontend — bỏ qua)"; fi

test:
	cd $(BACKEND) && $(UV) run pytest -q

test-unit:
	cd $(BACKEND) && $(UV) run pytest tests/unit -q

e2e:
	@if [ -f $(FRONTEND)/package.json ]; then cd $(FRONTEND) && pnpm exec playwright test; \
	else echo "(chưa có frontend — bỏ qua)"; fi

eval:
	@if [ -d $(BACKEND)/eval ]; then cd $(BACKEND) && $(UV) run python -m eval $(if $(EVAL_DRY_RUN),--dry-run,--package "$(EVAL_PACKAGE)" --labels "$(EVAL_LABELS)"); \
	else echo "(chưa có backend/eval — TASK-029)"; fi
