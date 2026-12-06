import statistics
import sys
import time
import tracemalloc
import platform
import sysconfig
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.data_loader import load_comparables, load_target
from src.pricing_engine import price_bond
from src.uncertainty import bootstrap_prices


def percentile(values, proportion):
    ordered = sorted(values)
    position = (len(ordered) - 1) * proportion
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def main():
    root = Path(__file__).resolve().parents[1]
    target = load_target(str(root / "data" / "target_bond.json"))
    comparables = load_comparables(str(root / "data" / "sample_bonds.csv"))
    timings = []
    for _ in range(100):
        started = time.perf_counter()
        price_bond(target, comparables)
        timings.append((time.perf_counter() - started) * 1000)

    tracemalloc.start()
    uncertainty_started = time.perf_counter()
    bootstrap_prices(target, comparables, simulations=2000)
    uncertainty_ms = (time.perf_counter() - uncertainty_started) * 1000
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print("Valuation benchmark")
    print("python=%s" % platform.python_version())
    print("platform=%s" % platform.platform())
    print("architecture=%s" % platform.machine())
    print("runs=100")
    print("average_ms=%.3f" % statistics.mean(timings))
    print("median_ms=%.3f" % statistics.median(timings))
    print("p95_ms=%.3f" % percentile(timings, 0.95))
    print("throughput_per_sec=%.1f" % (1000.0 / statistics.mean(timings)))
    print("uncertainty_2000_ms=%.3f" % uncertainty_ms)
    print("bootstrap_peak_bytes=%d" % peak)


if __name__ == "__main__":
    main()
