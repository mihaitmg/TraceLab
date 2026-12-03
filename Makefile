# TraceLab task runner — single entry point for local development and CI.

SHELL := /bin/bash
.DEFAULT_GOAL := help

BACKEND  := backend
FRONTEND := frontend
UV       := uv --directory $(BACKEND)

.PHONY: help setup be-setup fe-setup \
        be-lint be-format be-type be-test-unit be-test-int be-test \
        fe-lint fe-type fe-test fe-build \
        contracts contracts-check docker-build docker-smoke dev ci

help: ## List available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- setup
setup: be-setup fe-setup ## Install all dependencies

be-setup: ## Install backend dependencies (uv, frozen lockfile)
	$(UV) sync --frozen

fe-setup: ## Install frontend dependencies
	@if [ -f $(FRONTEND)/package.json ]; then npm --prefix $(FRONTEND) ci; else echo "frontend not scaffolded yet"; fi

# ---------------------------------------------------------------- backend
be-lint: ## Ruff lint + format check
	$(UV) run ruff check .
	$(UV) run ruff format --check .

be-format: ## Apply ruff formatting and autofixes
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

be-type: ## Strict static typecheck
	$(UV) run mypy

be-test-unit: ## Pure unit tests (no gdb/valgrind needed)
	$(UV) run pytest -m "not integration"

be-test-int: ## Integration tests against real gcc/gdb/valgrind
	$(UV) run pytest -m integration

be-test: ## All backend tests with coverage
	$(UV) run pytest --cov=tracelab --cov-report=term-missing

# ---------------------------------------------------------------- frontend
fe-lint: ## ESLint
	npm --prefix $(FRONTEND) run lint

fe-type: ## TypeScript typecheck
	npm --prefix $(FRONTEND) run typecheck

fe-test: ## Vitest unit tests
	npm --prefix $(FRONTEND) run test

fe-build: ## Production bundle
	npm --prefix $(FRONTEND) run build

# ---------------------------------------------------------------- contracts
contracts: ## Regenerate frontend TS types from backend Pydantic models
	$(UV) run python scripts/export_schema.py build/contracts.schema.json
	npm --prefix $(FRONTEND) run contracts

contracts-check: contracts ## Fail if generated contracts drifted
	git diff --exit-code -- $(FRONTEND)/src/api/contracts.gen.ts

# ---------------------------------------------------------------- docker
docker-build: ## Build hardened runtime image
	docker build -f docker/Dockerfile --target runtime -t tracelab:local .

docker-smoke: ## Boot hardened compose stack and run smoke checks
	docker compose -f docker/compose.yaml up -d --wait
	$(UV) run python scripts/smoke.py; status=$$?; \
		docker compose -f docker/compose.yaml down; exit $$status

# ---------------------------------------------------------------- aggregate
dev: ## Run backend (reload) and frontend dev servers
	$(UV) run uvicorn tracelab.api.app:create_app --factory --reload --port 8080 & \
		npm --prefix $(FRONTEND) run dev; kill %1

ci: be-lint be-type be-test fe-lint fe-type fe-test fe-build contracts-check ## Every gate
