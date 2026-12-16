all:

.PHONY: format check test
format:
	pdm run ruff format

check:
	pdm run ruff check
	pdm run ruff format --check
	$(MAKE) test

test:
	pdm run python -m unittest discover
