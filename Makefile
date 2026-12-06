PYTHON ?= python

.PHONY: install generate run-all rerun-day4 dashboard test lint clean

install:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"

generate:
	$(PYTHON) -m src.generate_batches

run-all:
	$(PYTHON) -m src.orchestrator --all-batches

rerun-day4:
	$(PYTHON) -m src.orchestrator --batch day_04

dashboard:
	$(PYTHON) -m src.export_dashboard_data

test:
	pytest

lint:
	ruff check src tests

clean:
	rm -rf warehouse/*.duckdb* data/incoming/day_* reports/*.json reports/*.md .pytest_cache .ruff_cache
