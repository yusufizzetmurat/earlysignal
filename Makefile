.PHONY: db migrate api web demo check test

db:
	docker compose up -d --wait db

migrate: db
	cd backend && uv run alembic upgrade head

api:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

web:
	cd frontend && npm run dev

demo: migrate
	cd backend && uv run python -m app.cli demo

check:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
	cd frontend && npm run lint && npm run typecheck

test:
	cd backend && uv run pytest
