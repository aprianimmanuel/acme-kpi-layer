.PHONY: setup debug build test docs docs-serve qa scan guard reconcile lint pytest clean help

DBT ?= DBT_PROFILES_DIR=. uv run dbt
DOCS_PORT ?= 8080
DENYLIST ?= $(HOME)/Documents/Project/side-hustle/.denylist-private.txt

help:
	@echo "make setup  uv sync + dbt deps"
	@echo "make debug  dbt debug"
	@echo "make build  dbt build"
	@echo "make test   dbt test"
	@echo "make docs   dbt docs generate (builds first if data/acme.duckdb is missing, so the catalog is filled)"
	@echo "make docs-serve  serve target/ docs on 127.0.0.1:$(DOCS_PORT) (DOCS_PORT=... to change); local only, never publish target/"
	@echo "make qa     guard + lint + pytest + parse + build + test + reconcile"
	@echo "make reconcile  gold vs an independent rebuild from bronze + manifest (after build)"
	@echo "make lint   ruff check + format check (scripts/, tests_py/)"
	@echo "make pytest pytest for scripts/"
	@echo "make scan   grep repo for denylisted words"
	@echo "make guard  fail if a model reads the defect manifest, or a report model does more than reshape metric_registry (scripts/guard_reports.py)"
	@echo "make clean  dbt clean and remove the local DuckDB file"

setup:
	uv sync
	$(DBT) deps

debug:
	$(DBT) debug

build:
	$(DBT) build

test:
	$(DBT) test

# docs needs the built tables for the catalog (column types, row counts); from a fresh
# clone it builds first. target/ holds absolute local paths: serve it locally, never publish it.
docs:
	@test -f data/acme.duckdb || $(MAKE) build
	$(DBT) docs generate

# Bound to the loopback address on purpose: not reachable from other machines.
docs-serve: docs
	$(DBT) docs serve --host 127.0.0.1 --port $(DOCS_PORT) --no-browser

# First pass of the NDA check. The denylist lives outside the repo.
# logs/ and target/ are gitignored dbt output that holds local machine paths;
# they are skipped here and must never be published (see README).
scan:
	@test -f "$(DENYLIST)" || { echo "Denylist not found: $(DENYLIST)"; exit 2; }
	@tmp=$$(mktemp); trap 'rm -f "$$tmp"' EXIT; \
	sed -e 's/\r$$//' -e 's/[[:space:]]*$$//' "$(DENYLIST)" | grep -vE '^(#|$$)' > "$$tmp"; \
	n=$$(wc -l < "$$tmp"); \
	[ "$$n" -gt 0 ] || { echo "Denylist has no usable terms"; exit 2; }; \
	echo "scanning with $$n terms (blank lines and # comments ignored)"; \
	if grep -rilIF -f "$$tmp" --exclude-dir=logs --exclude-dir=target --exclude-dir=.venv --exclude-dir=.git . ; then \
	  echo "SCAN FAILED: denylisted term found in the files listed above"; exit 1; \
	else echo "scan clean"; fi

# The defect manifest is the answer key: only tests may read it.
guard:
	@if grep -rnE 'defects_manifest|truth_path|reconcile_with_manifest' models/ ; then \
	  echo "GUARD FAILED: a model refers to the defect manifest"; exit 1; \
	else echo "guard ok: no model reads the defect manifest"; fi
	@# Report models only reshape metric_registry. Parsed with DuckDB's parser: must read
	@# ref('metric_registry') and no other Jinja or table, no constant in a select list or CTE,
	@# no sampling or columns(), no window function, no function or operator except
	@# max(case when metric_id = '...' then <column> end), casts only to date/timestamp/varchar.
	@# Files: every rpt_* file under models/ at any depth; a rpt_* file outside models/gold
	@# fails. Rules and tests: scripts/guard_reports.py, tests_py/test_guard_reports.py.
	@uv run python scripts/guard_reports.py

# Independent expected values (scripts/expected_from_clean.py): rebuilds the clean orders
# from bronze + the defect manifest, checks them against truth.json, then compares the
# KPIs with metric_registry in data/acme.duckdb. Needs `make build` first.
reconcile:
	uv run python scripts/expected_from_clean.py --gold data/acme.duckdb

lint:
	uv run ruff check .
	uv run ruff format --check .

pytest:
	uv run pytest -q

qa: guard lint pytest
	$(DBT) parse
	$(DBT) build
	$(DBT) test
	$(MAKE) reconcile

clean:
	$(DBT) clean
	rm -f data/*.duckdb data/*.duckdb.wal
