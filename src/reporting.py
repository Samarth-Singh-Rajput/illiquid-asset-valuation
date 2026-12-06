import json
from typing import Dict


def valuation_report(result: Dict) -> str:
    return json.dumps(result, indent=2, sort_keys=True)
