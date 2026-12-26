# SPDX-License-Identifier: MIT
"""The three things the engine reads, and how their identifiers are compared.

A cost is a line the company booked or a payment it made. An e-invoice is a line
in the authority's download. Amounts are `Decimal`, parsed through
`consylr.money`, so one amount written four ways is one amount here as well.

**Identifiers are compared normalised, never raw.** An invoice number typed into
a ledger loses its leading zeros, gains a space, or swaps case. Tally's published
method keys on supplier number plus invoice number, and keys compared raw miss
exactly the cases an accountant spends the day on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

_NOT_ALNUM = re.compile(r"[^0-9A-Z]")
_SEGMENT = re.compile(r"[0-9A-Z]+")
_LEADING_ZEROS = re.compile(r"(?<![0-9])0+(?=[0-9])")


def ref(value: str | None) -> str:
    """An invoice number as a key: upper case, letters and digits only, and no
    leading zeros on any run of digits.

    `INV-0042`, `inv 42` and `INV/042` are one invoice. `INV-42A` and `INV-42`
    are not. Zeros are stripped per segment before the separators go, so
    `NAL35-00432` and `nal35 432` are one invoice too.
    """
    if not value:
        return ""
    return "".join(_LEADING_ZEROS.sub("", s) for s in _SEGMENT.findall(value.upper()))


def pin(value: str | None) -> str:
    """A tax number as a key: upper case, letters and digits only."""
    if not value:
        return ""
    return _NOT_ALNUM.sub("", value.upper())


@dataclass(frozen=True)
class Cost:
    """One cost the company claims. `source` says where it was read from."""

    id: str
    day: date
    supplier: str
    supplier_pin: str
    invoice_ref: str
    amount: Decimal
    vat: Decimal = Decimal(0)
    category: str = ""
    description: str = ""
    source: str = "ledger"


@dataclass(frozen=True)
class Invoice:
    """One line of the authority's e-invoice download.

    A credit note is an invoice with `credit_of` naming the invoice it reduces,
    and a positive `amount` that is the reduction.
    """

    number: str
    day: date
    supplier: str
    supplier_pin: str
    buyer_pin: str
    amount: Decimal
    vat: Decimal = Decimal(0)
    credit_of: str = ""

    @property
    def is_credit(self) -> bool:
        return bool(self.credit_of)


@dataclass(frozen=True)
class Payment:
    """One bank or mobile-money payment out of the company."""

    id: str
    day: date
    payee: str
    amount: Decimal
    reference: str = ""
    channel: str = "bank"
