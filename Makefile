.PHONY: install format lint typecheck test eval-demo diff-demo lint-self check

install:
	uv sync --extra dev

format:
	uv run ruff format src tests examples

lint:
	uv run ruff check src tests examples

typecheck:
	uv run mypy src

test:
	uv run pytest --cov=aekit --cov-report=term-missing

eval-demo:
	uv run aekit eval examples/golden_suite.yaml --target python:examples.sample_agent:run_sample_agent --strict

diff-demo:
	uv run aekit diff examples/baseline_snapshot.json examples/candidate_improved.json --fail-on-regression

lint-self:
	uv run aekit lint-context . --strict

check: lint typecheck test eval-demo diff-demo lint-self
