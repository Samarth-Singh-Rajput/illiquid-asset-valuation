import math

from src.cashflows import discount_cashflows, generate_cashflows
from src.models import Bond


def test_cashflows_are_complete_and_not_duplicated():
    bond = Bond(1000, 0.10, 2, 2, "A")
    flows = generate_cashflows(bond)
    assert len(flows) == 4
    assert sum(amount for _, amount in flows) == 1200.0
    assert flows[-1][1] == 1050.0


def test_discounted_price_is_finite():
    bond = Bond(1000, 0.10, 2, 2, "A")
    price = discount_cashflows(bond, 0.08)
    assert math.isfinite(price)
    assert 900 < price < 1100
