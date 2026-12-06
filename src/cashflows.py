from math import isfinite
from typing import List

from .models import Bond


def generate_cashflows(bond: Bond) -> List[tuple]:
    """Generate (period_end_in_years, amount) cash flows."""
    bond.validate()
    periods = round(bond.years_to_maturity * bond.coupon_frequency)
    if not periods:
        raise ValueError("years_to_maturity produces no payment periods")

    step = 1.0 / bond.coupon_frequency
    coupon = bond.face_value * bond.coupon_rate / bond.coupon_frequency
    cashflows = []
    for period in range(1, periods + 1):
        time = period * step
        amount = coupon
        if period == periods:
            amount += bond.face_value
        cashflows.append((time, amount))
    return cashflows


def discount_cashflows(bond: Bond, yield_decimal: float) -> float:
    bond.validate()
    if not isfinite(yield_decimal) or yield_decimal <= -1.0:
        raise ValueError("yield_decimal must be finite and greater than -1")

    period_yield = yield_decimal / bond.coupon_frequency
    discount_base = 1.0 + period_yield
    price = 0.0
    for time, amount in generate_cashflows(bond):
        period = time * bond.coupon_frequency
        price += amount / (discount_base ** period)
    if not isfinite(price):
        raise ArithmeticError("pricing calculation produced a non-finite value")
    return price
