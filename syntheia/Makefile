PYTHON ?= python
POETRY ?= pip
ENV_FILE ?= .env

setup:
	pip install -e .[dev]

fmt:
	$(PYTHON) -m black apps packages scripts
	$(PYTHON) -m ruff check --fix apps packages scripts

test:
	$(PYTHON) -m pytest -q

dev:
	uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000

migrate:
	$(PYTHON) scripts/migrate.py

seed:
	$(PYTHON) scripts/seed_docs.py --data-dir data

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker
