# TraceLab task runner — single entry point for local development and CI.

SHELL := /bin/bash
.DEFAULT_GOAL := help

BACKEND  := backend
FRONTEND := frontend
UV       := uv --directory $(BACKEND)

.PHONY: help setup be-setup fe-setup \
        be-lint be-format be-type be-test-unit be-test-int be-test \
        fe-lint fe-type fe-test fe-build \
        demo-recordings audit-fixtures profile-fixtures fe-build-demo fe-preview-demo \
        contracts contracts-check docker-test docker-test-int docker-build docker-run \
        docker-stop docker-save docker-smoke dev-check dev-setup dev ci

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

audit-fixtures: ## Re-record frontend audit fixtures from real Memcheck runs (needs gcc + valgrind)
	$(UV) run python scripts/record_audit_fixtures.py $(CURDIR)/$(FRONTEND)/src/test/fixtures/auditResponses.json

profile-fixtures: ## Re-record frontend profile fixtures from real Callgrind runs (needs gcc + valgrind)
	$(UV) run python scripts/record_profile_fixtures.py $(CURDIR)/$(FRONTEND)/src/test/fixtures/profileResponses.json

# ---------------------------------------------------------------- static demo
# SOURCE_DATE_EPOCH (the last commit touching the presets) stamps created_at on a new or
# changed recording; an unchanged one keeps its file and stamp, so a re-run leaves an
# unchanged preset byte-identical on the same toolchain.
demo-recordings: ## Re-trace every preset into frontend/public/recordings (needs gcc + gdb)
	SOURCE_DATE_EPOCH=$$(git log -1 --format=%ct -- $(FRONTEND)/src/presets/c) \
		$(UV) run python scripts/generate_demo_recordings.py \
		$(CURDIR)/$(FRONTEND)/src/presets/c $(CURDIR)/$(FRONTEND)/public/recordings

fe-build-demo: ## Static demo bundle in frontend/dist-demo (VITE_BASE_PATH, default /TraceLab/)
	npm --prefix $(FRONTEND) run build:demo

fe-preview-demo: ## Serve the static demo bundle on :4173
	npm --prefix $(FRONTEND) run preview:demo

# ---------------------------------------------------------------- docker
# Images are built for this machine's CPU (linux/amd64 or linux/arm64) unless
# DOCKER_PLATFORM names another one, e.g. `make docker-save DOCKER_PLATFORM=linux/arm64`
# to ship to an Apple Silicon Mac. GDB cannot ptrace under CPU emulation, so an image
# only traces on the architecture it was built for.
TRACELAB_IMAGE   ?= tracelab:latest
TRACELAB_PORT    ?= 8080
DOCKER_PLATFORM  ?=
PORTABLE_ARCHIVE ?= dist/tracelab-portable.tar.gz
export TRACELAB_IMAGE TRACELAB_PORT
COMPOSE := docker compose -f docker/compose.yaml
# --wait-timeout: an entrypoint that refuses to start puts the container in a restart
# loop, and `up --wait` would otherwise wait for it forever.
COMPOSE_UP := $(COMPOSE) up -d --wait --wait-timeout 120

# Same sandbox as compose.yaml: no capabilities, no-new-privileges, the TraceLab seccomp
# profile, read-only root and an exec-enabled tmpfs for the per-test workspaces.
DOCKER_SANDBOX := --cap-drop ALL --security-opt no-new-privileges:true \
	--security-opt seccomp=docker/seccomp/tracelab.json --pids-limit 512 \
	--read-only --tmpfs /tmp:size=1g,mode=1777,exec,nosuid,nodev

docker-test: ## Lint + unit tests in the image build, then integration tests in the hardened sandbox
	docker build -f docker/Dockerfile --target test -t tracelab:test .
	docker build -f docker/Dockerfile --target test-env -t tracelab:test-env .
	$(MAKE) docker-test-int

# -e CI forwards the runner's CI flag (when set) so wall-clock budgets allow for a VM.
# tini is PID 1, as in the runtime image: pytest as PID 1 would inherit every orphan in the
# container and never reap it. The tests still see each leftover: pytest is a subreaper.
docker-test-int: ## Integration tests inside an already built tracelab:test-env image
	docker run --rm $(DOCKER_SANDBOX) -e CI tracelab:test-env \
		tini -g -- pytest -p no:cacheprovider -q -m integration

docker-build: ## Build the self-contained runtime image (tracelab:latest; DOCKER_PLATFORM=linux/arm64 to cross-build)
	docker build -f docker/Dockerfile --target runtime \
		$(if $(DOCKER_PLATFORM),--platform $(DOCKER_PLATFORM)) -t $(TRACELAB_IMAGE) .

docker-run: docker-build ## Build, then start the hardened container on TRACELAB_PORT (default 8080)
	@$(COMPOSE_UP) || { $(COMPOSE) logs --no-color --tail 40; exit 1; }
	@echo "TraceLab is running at http://localhost:$(TRACELAB_PORT)  (stop it with: make docker-stop)"

docker-stop: ## Stop and remove the TraceLab container
	$(COMPOSE) down --volumes --remove-orphans

docker-save: docker-build ## Export image + compose.yaml + seccomp profile to dist/tracelab-portable.tar.gz (offline, docker load)
	docker/save-portable.sh $(TRACELAB_IMAGE) $(PORTABLE_ARCHIVE)

docker-smoke: docker-build ## Build, boot the hardened stack and smoke-test UI, traces, audit and sandbox
	@status=0; \
		$(COMPOSE_UP) || status=$$?; \
		if [ $$status -eq 0 ]; then \
			SMOKE_URL=http://127.0.0.1:$(TRACELAB_PORT) SMOKE_COMPOSE_FILE=$(CURDIR)/docker/compose.yaml \
				$(UV) run python scripts/smoke.py || status=$$?; \
		fi; \
		if [ $$status -ne 0 ]; then $(COMPOSE) logs --no-color; fi; \
		$(COMPOSE) down --volumes --remove-orphans; exit $$status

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
	if command -v gdb >/dev/null 2>&1 && ! gdb -nx -batch -iex 'set auto-load off' \
		-ex 'python import gdb; assert hasattr(gdb, "MICommand")' >/dev/null 2>&1; then \
		echo "dev-check: gdb must be built with Python and provide gdb.MICommand (GDB >= 13): tracing loads TraceLab's GDB extension" >&2; \
		status=1; \
	fi; \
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
ci:be-lint be-type be-test fe-lint fe-type fe-test fe-build fe-build-demo contracts-check ## Every gate
