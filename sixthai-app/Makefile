# SixthAI beta. Run `make help`. Every target prints a clear message if a tool is missing.
COMPOSE   = docker compose -f infra/docker-compose.yml --env-file .env
SPIKE    ?= ../sixthai-spike
HEALTH_URL ?= http://localhost/api/health

.PHONY: help up down logs test test-api test-web lint lint-api lint-web check e2e eval deploy backup

help:
	@echo "targets: up down logs test lint check e2e eval deploy backup"

define need
	@command -v $(1) >/dev/null 2>&1 || { echo "MISSING TOOL: $(1). $(2)"; exit 1; }
endef

.env:
	@echo "No .env found. Run: cp .env.example .env  and fill it in."; exit 1

up: .env
	$(call need,docker,Install Docker Engine with the compose plugin.)
	$(COMPOSE) up -d --build

down:
	$(call need,docker,Install Docker Engine with the compose plugin.)
	$(COMPOSE) down

logs:
	$(call need,docker,Install Docker Engine with the compose plugin.)
	$(COMPOSE) logs -f --tail=200

test: test-api test-web

test-api:
	$(call need,python3,Install Python 3.12.)
	cd api && PYTHONPATH=$(abspath $(SPIKE)):. python3 -m pytest -q

test-web:
	$(call need,npm,Install Node 22.)
	cd web && npx vitest run

lint: lint-api lint-web

lint-api:
	$(call need,ruff,pip install ruff)
	$(call need,mypy,pip install mypy)
	cd api && ruff check . && PYTHONPATH=$(abspath $(SPIKE)):. mypy app

lint-web:
	$(call need,npm,Install Node 22.)
	cd web && npx eslint . && npx tsc --noEmit

check: lint test

e2e:
	$(call need,npm,Install Node 22.)
	cd web && npx playwright test

eval:
	$(call need,python3,Install Python 3.12.)
	cd $(SPIKE) && python3 scripts/eval_synthetic.py

deploy: .env
	$(call need,docker,Install Docker Engine with the compose plugin.)
	$(call need,curl,Install curl.)
	$(COMPOSE) pull --ignore-buildable
	$(COMPOSE) build
	$(COMPOSE) up -d
	$(COMPOSE) exec -T api alembic upgrade head
	@echo "Waiting for $(HEALTH_URL) ..."
	@ok=0; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do \
	  if curl -fsS -o /dev/null "$(HEALTH_URL)"; then ok=1; break; fi; sleep 5; done; \
	  if [ $$ok -eq 1 ]; then echo "HEALTH CHECK PASSED"; else echo "HEALTH CHECK FAILED: $(HEALTH_URL). Run make logs."; exit 1; fi

backup: .env
	$(call need,docker,Install Docker Engine with the compose plugin.)
	$(COMPOSE) run --rm backup /backup.sh
