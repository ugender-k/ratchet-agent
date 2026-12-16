COUPONS = {"SAVE5": ("fixed", 5.0), "TEN": ("percent", 10.0)}


def line_total(price: float, qty: int) -> float:
    return round(price * qty, 2)


def bulk_discount(subtotal: float, qty: int) -> float:
    """10% off when qty >= 10 (inclusive)."""
    if qty >= 10:
        return round(subtotal * 0.9, 2)
    return subtotal


def apply_coupon(total: float, code: str | None) -> float:
    kind, val = COUPONS.get(code, (None, 0))
    if kind == "fixed":
        return max(total - val, 0.0)
    if kind == "percent":
        return round(total * (1 - val / 100), 2)
    return total


def add_tax(total: float, rate: float) -> float:
    return round(total * (1 + rate), 2)


def order_total(lines, coupon=None, tax=0.0) -> float:
    sub = sum(bulk_discount(line_total(p, q), q) for p, q in lines)
    return add_tax(apply_coupon(sub, coupon), tax)


class Stock:
    def __init__(self, items=None):
        self.items = dict(items or {})

    def add(self, sku: str, n: int) -> None:
        self.items[sku] = self.items.get(sku, 0) + n

    def remove(self, sku: str, n: int) -> None:
        if self.items.get(sku, 0) < n:
            raise ValueError("insufficient stock")
        self.items[sku] -= n
