# SPDX-License-Identifier: MIT
"""When a supplier's name alone may say two names are one supplier.

A name match is evidence only where no tax number settles it, so a false match
supports a cost with another supplier's invoice. These pairs are the review's:
each scored at or above the 0.88 threshold before the rules in `names`.
"""

from __future__ import annotations

import pytest

from consylr.einvoice import names

THRESHOLD = 0.88


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("ABC Traders", "ABD Traders"),
        ("A1 Supplies", "A2 Supplies"),
        ("Jumbo Hardware", "Jambo Hardware"),
        ("Twiga Foods", "Twiga Feeds"),
        ("Unga Ltd", "Unga Farm Care"),
        ("Kamau Enterprises", "Kamau and Sons Enterprises"),
        ("Co-operative Bank", "Operative Bank"),
        ("Mlima Hardware", "Mlima Stationers"),
        ("Kenya Power", "Kenya Pipeline"),
        ("Nairobi Hardware Ltd", "Nakuru Hardware Ltd"),
        ("Total Kenya", "Total Uganda"),
    ],
)
def test_two_suppliers_are_not_one(a: str, b: str) -> None:
    assert names.similarity(a, b) < THRESHOLD


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Mlima Stationers", "MLIMA STATIONERS LIMITED"),
        ("Mlima Stationers (K) Ltd", "Mlima Stationers"),
        ("Mlima Stationers", "Mlima Stationers and Sons Ltd"),
        ("Mlima Stationars", "Mlima Stationers"),
        ("Kilimanjro Motors", "Kilimanjaro Motors Ltd"),
        ("Trading Acme", "Acme Trading Co"),
        ("Co-operative Bank", "Cooperative Bank"),
    ],
)
def test_one_supplier_written_two_ways_is_one(a: str, b: str) -> None:
    assert names.similarity(a, b) >= THRESHOLD


def test_a_hyphen_joins_a_word_rather_than_starting_a_legal_form() -> None:
    assert names.canonical("Co-operative Bank Ltd") == "cooperative bank"
