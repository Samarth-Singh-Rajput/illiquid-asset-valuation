import csv
import json
from pathlib import Path
from typing import List, Tuple

from .models import Bond, Comparable


def optional_float(value) -> float:
    if value is None or str(value).strip() == "":
        return None
    return float(value)


def load_target(path: str) -> Bond:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return Bond(
        face_value=float(data["face_value"]),
        coupon_rate=float(data["coupon_rate"]),
        years_to_maturity=float(data["years_to_maturity"]),
        coupon_frequency=int(data["coupon_frequency"]),
        rating=str(data["rating"]),
        isin=str(data.get("isin", "TARGET")),
    )


def load_comparables(path: str) -> List[Comparable]:
    comparables = []
    with open(path, "r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            comparables.append(
                Comparable(
                    isin=row["isin"].strip(),
                    rating=row["rating"].strip(),
                    years_to_maturity=float(row["years_to_maturity"]),
                    coupon_rate=float(row["coupon_rate"]),
                    yield_decimal=float(row["yield_decimal"]),
                    spread_bps=optional_float(row.get("spread_bps")),
                    age_days=float(row.get("age_days") or 0),
                    bid=optional_float(row.get("bid")),
                    ask=optional_float(row.get("ask")),
                )
            )
    return comparables
