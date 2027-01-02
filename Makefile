# Makefile for Finance_Track_Web
#
# A single source of truth for dev/CI commands. Targets mirror the steps in
# .github/workflows/ci.yml so `make ci` reproduces the pipeline locally.
#
# Windows note: `make` is not native to Windows. Run these targets through
# Git Bash (or WSL); they work natively on macOS, Linux, and in CI.

.DEFAULT_GOAL := help
.PHONY: help install hooks lint format typecheck test e2e precommit ci translations run docker-build docker-run clean

help: ## List available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

install: ## Install runtime + dev dependencies (editable)
	pip install -e .[dev]

hooks: ## Install pre-commit git hooks
	pre-commit install

lint: ## Lint and check formatting (non-mutating; matches CI)
	ruff check
	ruff format --check

format: ## Auto-fix lint issues and reformat code
	ruff check --fix
	ruff format

typecheck: ## Run strict mypy type checking on src/
	mypy src

test: ## Run the test suite with coverage (excludes browser e2e tests)
	pytest tests -v --cov

# Needs Chromium once: `python -m playwright install chromium` (add --with-deps
# on a fresh Linux box). See docs/development.md "End-to-end browser tests" for the
# E2E_CHROMIUM_PATH / E2E_CDN_DIR knobs.
e2e: ## Run the Playwright end-to-end browser tests
	pytest -m e2e tests/e2e -v

precommit: ## Run all pre-commit hooks against every file
	pre-commit run --all-files

ci: lint typecheck precommit test ## Run the full CI pipeline locally

translations: ## Refresh and compile the catalogs in src/translations
	pybabel -q extract -F babel.cfg -k lazy_gettext --no-location -o messages.pot .
	pybabel -q update -i messages.pot -d src/translations --no-fuzzy-matching --ignore-obsolete
	pybabel compile -d src/translations

run: ## Run the Flask dev server (from src/)
	cd src && flask run

docker-build: ## Build the Docker image
	docker build -t finance-track-web .

# A published port reaches the app from the Docker bridge, so remote access must
# be allowed. Credentials and the session key are passed through from the host
# environment when set (export FINANCE_ADMIN_USERNAME / FINANCE_ADMIN_PASSWORD_HASH
# / FLASK_SECRET_KEY first; generate a hash with `cd src && python -m setup.config`).
docker-run: ## Run the Docker image on port 7070 with a data volume (uses FINANCE_ADMIN_* from env)
	docker run -p 7070:7070 -v finance_data:/app/data \
		-e FINANCE_ALLOW_REMOTE=true \
		-e FINANCE_ADMIN_USERNAME -e FINANCE_ADMIN_PASSWORD_HASH -e FLASK_SECRET_KEY \
		finance-track-web

clean: ## Remove caches and coverage artifacts
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage coverage.xml \
		pytest.xml pytest-coverage.txt
	find . -type d -name '__pycache__' -prune -exec rm -rf {} +
