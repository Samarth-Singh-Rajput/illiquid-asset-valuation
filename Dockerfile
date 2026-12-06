FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --requirement requirements.txt
COPY . .
CMD ["python", "-m", "src.app", "--target", "data/target_bond.json", "--comparables", "data/sample_bonds.csv", "--simulations", "2000"]
