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
_RUN = re.compile(r"[A-Z]+|[0-9]+")


def _runs(value: str | None) -> list[str]:
    """Letter runs and digit runs, digit runs without their leading zeros."""
    if not value:
        return []
    return [r.lstrip("0") or "0" if r.isdigit() else r for r in _RUN.findall(value.upper())]


def ref(value: str | None) -> str:
    """An invoice number as a key: its runs of letters and of digits, upper case,
    each digit run without leading zeros, joined by a boundary.

    `INV-0042`, `inv 42`, `INV/042` and `INV0042` are one invoice: a letter
    meeting a digit is a boundary whether or not a separator was typed.
    `12-3` and `1-23` are two invoices, because a separator between digits is
    the only thing telling them apart. `INV-42A` and `INV-42` are two as well.
    """
    return "-".join(_runs(value))


def loose_ref(value: str | None) -> str:
    """The same key with every boundary dropped, so `12-3` and `123` agree.

    Too loose to match on alone: `12-3` and `1-23` agree here as well. It is a
    fallback for a number typed without its separator, used only where amount
    and supplier agree too.
    """
    return "".join(_runs(value))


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
