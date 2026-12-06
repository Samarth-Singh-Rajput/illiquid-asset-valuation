.PHONY: run test dashboard benchmark install clean

install:
	@python3.12 -m venv .venv
	@.venv/bin/python -m pip install --upgrade pip==25.3
	@.venv/bin/python -m pip install --requirement requirements.txt

run:
	@.venv/bin/python -m src.app --target data/target_bond.json --comparables data/sample_bonds.csv --simulations 2000

test:
	@.venv/bin/python -m pytest -q

dashboard:
	@.venv/bin/python -m streamlit run dashboard.py

benchmark:
	@.venv/bin/python benchmarks/benchmark.py

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -exec rm -rf {} +
