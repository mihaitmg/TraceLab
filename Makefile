# TraceLab task runner — single entry point for local development and CI.

SHELL := /bin/bash
.DEFAULT_GOAL := help

BACKEND  := backend
FRONTEND := frontend
UV       := uv --directory $(BACKEND)

.PHONY: help setup be-setup fe-setup \
        be-lint be-format be-type be-test-unit be-test-int be-test \
        fe-lint fe-type fe-test fe-build \
        contracts contracts-check docker-test docker-test-int docker-build docker-smoke \
        dev-check dev-setup dev ci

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
TRACELAB_PORT ?= 8080
export TRACELAB_PORT
COMPOSE := docker compose -f docker/compose.yaml

# Same sandbox as compose.yaml: no capabilities, no-new-privileges, the TraceLab seccomp
# profile, read-only root and an exec-enabled tmpfs for the per-test workspaces.
DOCKER_SANDBOX := --cap-drop ALL --security-opt no-new-privileges:true \
	--security-opt seccomp=docker/seccomp/tracelab.json --pids-limit 512 \
	--read-only --tmpfs /tmp:size=1g,mode=1777,exec,nosuid,nodev

docker-test: ## Lint + unit tests in the image build, then integration tests in the hardened sandbox
	docker build -f docker/Dockerfile --target test -t tracelab:test .
	docker build -f docker/Dockerfile --target test-env -t tracelab:test-env .
	$(MAKE) docker-test-int

docker-test-int: ## Integration tests inside an already built tracelab:test-env image
	docker run --rm $(DOCKER_SANDBOX) tracelab:test-env \
		pytest -p no:cacheprovider -q -m integration

docker-build: ## Build hardened runtime image
	docker build -f docker/Dockerfile --target runtime -t tracelab:local .

docker-smoke: ## Boot hardened compose stack and run smoke checks
	$(COMPOSE) up -d --wait
	SMOKE_URL=http://127.0.0.1:$(TRACELAB_PORT) SMOKE_COMPOSE_FILE=$(CURDIR)/docker/compose.yaml \
		$(UV) run python scripts/smoke.py; \
		status=$$?; \
		if [ $$status -ne 0 ]; then $(COMPOSE) logs --no-color; fi; \
		$(COMPOSE) down --volumes; exit $$status

# ---------------------------------------------------------------- local development
DEV_BACKEND_PORT ?= 8080
FRONTEND_INSTALLED := $(FRONTEND)/node_modules/.package-lock.json

dev-check: ## Verify the tools local development needs
	@status=0; \
	for tool in uv node npm; do \
		command -v $$tool >/dev/null 2>&1 || { echo "dev-check: '$$tool' is required but not on PATH" >&2; status=1; }; \
	done; \
	for tool in gcc gdb valgrind prlimit; do \
		command -v $$tool >/dev/null 2>&1 || echo "dev-check: warning: '$$tool' not found; tracing and audits need gcc, gdb, valgrind and prlimit (util-linux)" >&2; \
	done; \
	exit $$status

dev-setup: dev-check $(FRONTEND_INSTALLED) ## Sync backend deps; install frontend deps when missing or outdated
	$(UV) sync

# npm writes node_modules/.package-lock.json on every install: rebuild when it is missing
# (no node_modules yet) or older than the manifests.
$(FRONTEND_INSTALLED): $(FRONTEND)/package.json $(FRONTEND)/package-lock.json | dev-check
	npm --prefix $(FRONTEND) install
	@touch $@

dev: dev-setup ## Run backend (reload) and Vite dev servers; Ctrl+C stops both
	$(UV) run --no-sync python scripts/dev.py --port $(DEV_BACKEND_PORT)

# ---------------------------------------------------------------- aggregate
ci:be-lint be-type be-test fe-lint fe-type fe-test fe-build contracts-check ## Every gate
