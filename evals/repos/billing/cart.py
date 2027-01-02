import money


class Cart:
    def __init__(self):
        self.items: dict[str, tuple[float, int]] = {}

    def add(self, name: str, price: float, qty: int = 1) -> None:
        old = self.items.get(name, (price, 0))[1]
        self.items[name] = (price, qty + old)

    def subtotal(self) -> float:
        return money.round_cents(sum(price * qty for price, qty in self.items.values()))

    def total(self, rate: float = 0.0) -> float:
        return money.apply_rate(self.subtotal(), rate)

    def installments(self, n: int, rate: float = 0.0) -> list[float]:
        return money.split(self.total(rate), n)
