from dataclasses import dataclass
from math import isfinite
from typing import Optional


@dataclass(frozen=True)
class Bond:
    face_value: float
    coupon_rate: float
    years_to_maturity: float
    coupon_frequency: int
    rating: str = "NR"
    isin: str = "TARGET"

    def validate(self) -> None:
        if not isfinite(self.face_value) or self.face_value <= 0:
            raise ValueError("face_value must be a finite positive number")
        if not isfinite(self.coupon_rate) or self.coupon_rate < 0:
            raise ValueError("coupon_rate must be a finite non-negative number")
        if not isfinite(self.years_to_maturity) or self.years_to_maturity <= 0:
            raise ValueError("years_to_maturity must be a finite positive number")
        if self.coupon_frequency not in (1, 2, 4, 12):
            raise ValueError("coupon_frequency must be 1, 2, 4, or 12")


@dataclass(frozen=True)
class Comparable:
    isin: str
    rating: str
    years_to_maturity: float
    coupon_rate: float
    yield_decimal: float
    spread_bps: Optional[float] = None
    age_days: float = 0
    bid: Optional[float] = None
    ask: Optional[float] = None
