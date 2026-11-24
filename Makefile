.PHONY: setup check

setup:
	uv venv --clear .venv
	uv pip install --python .venv/bin/python -e ".[dev,dbt]"

check:
	. .venv/bin/activate && scripts/check_all.sh
