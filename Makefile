.PHONY: setup debug build test docs qa scan clean help

DBT ?= DBT_PROFILES_DIR=. uv run dbt
DENYLIST ?= $(HOME)/Documents/Project/side-hustle/.denylist-private.txt

help:
	@echo "make setup  uv sync + dbt deps"
	@echo "make debug  dbt debug"
	@echo "make build  dbt build"
	@echo "make test   dbt test"
	@echo "make docs   dbt docs generate"
	@echo "make qa     parse + build + test"
	@echo "make scan   grep repo for denylisted words"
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

docs:
	$(DBT) docs generate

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

qa:
	$(DBT) parse
	$(DBT) build
	$(DBT) test

clean:
	$(DBT) clean
	rm -f data/*.duckdb data/*.duckdb.wal
