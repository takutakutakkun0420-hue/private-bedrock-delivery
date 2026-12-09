.PHONY: test demo

# Interpreter used by both targets. Override per invocation, for example:
#   make test PYTHON=/path/to/python3.12
PYTHON ?= python3

test:
	$(PYTHON) -B -m unittest discover -s tests -v

demo:
	$(PYTHON) -B acceptance.py --report fixtures/accepted.json --as-of 2026-12-01T10:10:00Z
