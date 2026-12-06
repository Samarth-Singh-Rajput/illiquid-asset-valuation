from src.data_loader import load_comparables, load_target
from src.pricing_engine import price_bond
from src.uncertainty import bootstrap_prices


def test_identical_inputs_produce_identical_results():
    target = load_target("data/target_bond.json")
    comparables = load_comparables("data/sample_bonds.csv")
    first = price_bond(target, comparables)
    second = price_bond(target, comparables)
    assert first == second


def test_uncertainty_is_within_reasonable_bond_range():
    target = load_target("data/target_bond.json")
    comparables = load_comparables("data/sample_bonds.csv")
    interval = bootstrap_prices(target, comparables, simulations=500)
    assert 0 < interval["interval_low"]
    assert interval["interval_high"] < 5 * target.face_value
