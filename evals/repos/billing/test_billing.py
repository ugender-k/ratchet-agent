from cart import Cart
from report import summary


def make(*items):
    c = Cart()
    for item in items:
        c.add(*item)
    return c


def test_subtotal_and_merging():
    c = make(("pen", 2.0, 3), ("pad", 5.0, 1), ("pen", 2.0, 2))
    assert c.subtotal() == 15.0


def test_total_applies_rate():
    assert make(("pen", 10.0, 2)).total(0.1) == 22.0


def test_installments_add_up():
    assert make(("pen", 10.0, 1)).installments(3) == [3.34, 3.33, 3.33]


def test_summary():
    s = summary([make(("a", 1.0, 1)), make(("b", 4.0, 2))], 0.5)
    assert s == {"count": 2, "revenue": 13.5, "largest": 12.0}
