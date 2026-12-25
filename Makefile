.PHONY: install format lint typecheck test eval-demo diff-demo gates-demo comment-gate-demo lint-self check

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

gates-demo:
	uv run aekit gates examples/gates_manifest.yaml --fast --strict

comment-gate-demo:
	uv run aekit lint-comments examples/clean_module.py --strict

lint-self:
	uv run aekit lint-context . --strict

check: lint typecheck test eval-demo diff-demo gates-demo comment-gate-demo lint-self
