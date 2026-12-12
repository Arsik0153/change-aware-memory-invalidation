"""Synthetic source copied into an empty repository by the offline check."""

import pytest


@pytest.mark.parametrize("value", [1, 2, 3, 4])
def test_total(value):
    prices = [value, value + 1, value + 2]
    subtotal = sum(prices)
    discount = min(prices)
    delivery = max(prices)
    expected = subtotal + delivery - discount
    actual = subtotal + delivery
    assert actual == expected
