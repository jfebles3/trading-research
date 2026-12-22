"""Version 1 micro contract units. A valid code does not certify a listed expiry."""
from dataclasses import dataclass
from decimal import Decimal
import re


@dataclass(frozen=True)
class Contract:
    symbol: str
    root: str
    tick_cents: int
    price_scale: int
    version: int = 1

    def price_to_ticks(self, value: str) -> int:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,12})?", value):
            raise ValueError("Invalid price")
        ticks = Decimal(value) * self.price_scale
        if ticks <= 0 or ticks != int(ticks):
            raise ValueError("Invalid or off-tick price")
        return int(ticks)


def contract(symbol: str) -> Contract:
    if isinstance(symbol, str):
        if re.fullmatch(r"MNQ[HMUZ][0-9]{2}", symbol):
            return Contract(symbol, "MNQ", 50, 4)
        if re.fullmatch(r"MGC[FGHJKMNQUVXZ][0-9]{2}", symbol):
            return Contract(symbol, "MGC", 100, 10)
    raise ValueError("Expected a dated MNQ or MGC contract")
