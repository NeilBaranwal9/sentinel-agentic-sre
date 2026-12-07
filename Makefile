.PHONY: setup lint typecheck test test-e2e test-ollama eval check-gates frontend-test build up down tf-validate

PYTHON := .venv/bin/python
RUFF := .venv/bin/ruff
MYPY := .venv/bin/mypy
PYTEST := .venv/bin/pytest

setup:
	uv venv --python 3.12 .venv
	uv pip install -e ".[dev]"
	cd frontend && npm install

lint:
	$(RUFF) check .
	$(RUFF) format --check .

typecheck:
	$(MYPY) sentinel_agent remediation_executor mcp_servers services evals

test:
	$(PYTEST) tests/unit tests/contract tests/security tests/load --cov=sentinel_agent --cov=remediation_executor --cov=mcp_servers --cov-fail-under=85 -v

eval:
	$(PYTHON) -m evals.harness --mode in-process
	$(PYTHON) -m evals.check_gates

frontend-test:
	cd frontend && npx tsc --noEmit && npm test -- --run && npm run build

up:
	docker compose up -d --build --wait

down:
	docker compose down -v

test-e2e:
	docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait
	$(PYTEST) tests/integration tests/e2e --ignore=tests/e2e/test_ollama_live.py -v

test-ollama:
	$(PYTEST) tests/e2e/test_ollama_live.py -v

tf-validate:
	docker run --rm -v "$(CURDIR)/infra/terraform:/tf" -w /tf hashicorp/terraform:1.9.8 init -backend=false
	docker run --rm -v "$(CURDIR)/infra/terraform:/tf" -w /tf hashicorp/terraform:1.9.8 fmt -check -recursive
	docker run --rm -v "$(CURDIR)/infra/terraform:/tf" -w /tf hashicorp/terraform:1.9.8 validate
