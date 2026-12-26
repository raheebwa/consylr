# SPDX-License-Identifier: MIT
"""The accepted expense total, computed the way the authority computes it.

The line matcher says which costs lack an invoice, and so who to write to. It
does not say what the authority will accept, because the authority does not
check line by line everywhere. **The check this engine is held to is the
authority's total, to the shilling**, so the total is predicted by the
authority's own published method, not by summing line verdicts.

Kenya, per KRA's expense validation guide (May 2026), s.4.0.1 and s.4.2: local
expenses, less the exempt rows, are tested against the eTIMS invoices received
with the buyer PIN correctly captured. A claim lower than what is supported is
allowed. The download is first adjusted as the guide says: duplicates removed by
invoice number, self-supply excluded, and credit notes netted off where their
original invoice is in the period.

Countries that check line by line accept what the line matcher supports.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from consylr.einvoice.countries import Country
from consylr.einvoice.match import (
    Settings,
    accepted_total,
    credits_by_invoice,
    exempt_rule,
    match,
)
from consylr.einvoice.records import Cost, Invoice, pin, ref

ZERO = Decimal(0)


@dataclass(frozen=True)
class Prediction:
    method: str
    accepted: Decimal
    exempt: Decimal
    #: Claimed costs the authority tests, that is, everything not exempt.
    declared: Decimal
    #: What the e-invoices support, after the authority's own adjustments.
    valid_invoices: Decimal


def valid_invoices(invoices: Sequence[Invoice], buyer_pin: str) -> Decimal:
    """Kenya's eTIMS purchases figure, after KRA's adjustments.

    Duplicates go by supplier and invoice number, on the strict key, so `12-3`
    and `1-23` stay two invoices. A credit note reduces the invoice it is
    linked to (`credits_by_invoice`) once, and only if that invoice counts.
    """
    buyer = pin(buyer_pin)
    kept: dict[tuple[str, str], Invoice] = {}
    for inv in invoices:
        if inv.is_credit or pin(inv.buyer_pin) != buyer or pin(inv.supplier_pin) == buyer:
            continue
        kept.setdefault((pin(inv.supplier_pin), ref(inv.number)), inv)
    total = sum((i.amount for i in kept.values()), ZERO)
    links = credits_by_invoice(list(kept.values()) + [i for i in invoices if i.is_credit])
    seen: set[tuple[str, str]] = set()
    for inv in kept.values():
        for cn in links.get(id(inv), []):
            mark = (pin(cn.supplier_pin), ref(cn.number))
            if mark not in seen:
                seen.add(mark)
                total -= cn.amount
    return total


def predict(
    costs: Sequence[Cost], invoices: Sequence[Invoice], country: Country, settings: Settings
) -> Prediction:
    exempt = sum((c.amount for c in costs if exempt_rule(c, settings)), ZERO)
    declared = sum((c.amount for c in costs if not exempt_rule(c, settings)), ZERO)
    if country.validation == "aggregate":
        valid = valid_invoices(invoices, settings.buyer_pin)
        return Prediction(
            "aggregate", exempt + min(declared, max(valid, ZERO)), exempt, declared, valid
        )
    findings = match(costs, invoices, settings)
    supported = accepted_total(findings)
    return Prediction("line", supported, exempt, declared, supported - exempt)
