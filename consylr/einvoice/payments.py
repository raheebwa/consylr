# SPDX-License-Identifier: MIT
"""Bank and mobile-money payments that no booked cost accounts for.

A payment with no cost behind it is either an expense nobody booked, which can
be claimed if an invoice exists, or not an expense at all: a transfer, a loan
repayment, a tax payment. Which one is the accountant's call. So these are
listed for review and never added to the claim. Adding them would inflate the
very total the engine is checked on.

A payment accounts for a cost when the amounts agree within the tolerance, the
dates within the matching window, and the payee is the supplier by name, or the
payment's reference carries the cost's invoice number.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import timedelta

from consylr.einvoice import names
from consylr.einvoice.match import Settings
from consylr.einvoice.records import Cost, Payment, ref


def unbooked(paid: Sequence[Payment], costs: Sequence[Cost], settings: Settings) -> list[Payment]:
    window = timedelta(days=settings.after_days)
    reach = int(settings.tolerance) + 1
    # Costs by whole shilling, so a payment looks only at costs it could equal.
    by_amount: dict[int, list[Cost]] = defaultdict(list)
    for c in costs:
        by_amount[int(c.amount)].append(c)
    used: set[str] = set()
    out = []
    for p in sorted(paid, key=lambda p: (p.day, p.id)):
        near = [
            c for k in range(int(p.amount) - reach, int(p.amount) + reach + 1) for c in by_amount[k]
        ]
        hit = next(
            (
                c
                for c in sorted(near, key=lambda c: (abs((c.day - p.day).days), c.id))
                if c.id not in used
                and abs(c.amount - p.amount) <= settings.tolerance
                and abs(c.day - p.day) <= window
                and (
                    names.similarity(c.supplier, p.payee) >= settings.name_threshold
                    or (ref(c.invoice_ref) and ref(c.invoice_ref) in ref(p.reference))
                )
            ),
            None,
        )
        if hit is None:
            out.append(p)
        else:
            used.add(hit.id)
    return out
