import pytest
from shop import Stock, add_tax, apply_coupon, bulk_discount, order_total


def test_bulk_discount():
    assert bulk_discount(100.0, 9) == 100.0
    assert bulk_discount(100.0, 10) == 90.0


def test_coupons():
    assert apply_coupon(20.0, "SAVE5") == 15.0
    assert apply_coupon(3.0, "SAVE5") == 0.0
    assert apply_coupon(50.0, "TEN") == 45.0
    assert apply_coupon(50.0, "NOPE") == 50.0
    assert apply_coupon(50.0, None) == 50.0


def test_tax():
    assert add_tax(100.0, 0.2) == 120.0


def test_order_total():
    assert order_total([(2.0, 3), (1.0, 10)]) == 15.0
    assert order_total([(10.0, 1)], coupon="TEN", tax=0.1) == 9.9


def test_stock():
    s = Stock({"a": 3})
    s.remove("a", 3)
    assert s.items["a"] == 0
    with pytest.raises(ValueError):
        s.remove("a", 1)
    s.add("b", 2)
    assert s.items["b"] == 2
