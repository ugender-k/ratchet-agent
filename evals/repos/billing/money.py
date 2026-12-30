def round_cents(x: float) -> float:
    return round(x + 1e-9, 2)


def apply_rate(amount: float, rate: float) -> float:
    return round_cents(amount * (1 + rate))


def split(total: float, n: int) -> list[float]:
    """Split into n parts that add up exactly to total; the first parts absorb the leftover cents."""
    base, rem = divmod(round(total * 100), n)
    return [(base + (1 if i < rem else 0)) / 100 for i in range(n)]
