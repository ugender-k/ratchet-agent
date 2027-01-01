from cart import Cart


def summary(carts: list[Cart], rate: float = 0.0) -> dict:
    totals = [c.total(rate) for c in carts]
    return {"count": len(totals), "revenue": round(sum(totals), 2), "largest": max(totals, default=0.0)}
