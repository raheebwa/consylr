# SPDX-License-Identifier: MIT
"""Deciding, for every cost in a year, whether an e-invoice supports it.

**Strongest evidence claims first, across the whole year.** An invoice supports
one cost at most. The passes run in order of how much they rest on:

1. supplier number plus invoice number, which is Tally's published method and
   the baseline to beat;
2. supplier, amount and date, for a reference that was typed wrong or never
   typed at all;
3. supplier and a sum of two or more invoices, for a bill the supplier split.

A weaker pass only sees what the stronger ones left. Interleaving them per cost
lets an early cost's amount-only match take the invoice a later cost names
exactly. That is a false alarm on a cost that had perfect evidence.

**Ambiguity is a finding, not a coin toss.** When two different sets of invoices
fit a cost equally well, the cost goes to `REVIEW` with both sets named and
nothing supported. A guess that happens to be wrong is a false alarm on the
other cost. A guess that happens to be right is luck the accountant cannot
check.

**Duplicate means the evidence says so.** A cost is `DUPLICATE` only when it
names, by number, an invoice that another cost has already been matched to. Two
equal payments to one supplier in one month are often two real purchases, so an
amount-only collision is `MISSING`, which asks the supplier, and not `DUPLICATE`,
which drops the cost.

Exempt categories are settled before the amount passes, and after the
by-number pass. A salary line has no invoice, and it must not take a supplier's
invoice by coincidence of amount. A line that names an invoice number is still
matched to it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import combinations

from consylr.einvoice import names
from consylr.einvoice.records import Cost, Invoice, pin, ref

ZERO = Decimal(0)


class Status(StrEnum):
    SUPPORTED = "supported"
    EXEMPT = "exempt"
    WRONG_BUYER = "wrong_buyer"
    DUPLICATE = "duplicate"
    CREDITED = "credited"
    MISSING = "missing"
    REVIEW = "review"


@dataclass(frozen=True)
class Settings:
    """What one company's run depends on, all of it stated."""

    buyer_pin: str
    #: Category, as the cost carries it, to the rule that exempts it.
    exempt: Mapping[str, str] = field(default_factory=dict)
    #: The largest difference between cost and invoice that is rounding.
    tolerance: Decimal = Decimal("1.00")
    #: How far before the cost an invoice may be dated.
    before_days: int = 90
    #: How far after the cost a late invoice may be dated.
    after_days: int = 60
    name_threshold: float = 0.88
    max_split: int = 4
    #: Invoices considered for a split, nearest in date first.
    split_candidates: int = 16


@dataclass(frozen=True)
class Finding:
    """What was decided about one cost. `supported` is what the authority
    should accept of it, so an exempt cost is supported in full."""

    cost: Cost
    status: Status
    supported: Decimal
    invoices: tuple[str, ...] = ()
    basis: str = ""
    #: For `REVIEW`: each set of invoices that fitted equally well.
    alternatives: tuple[tuple[str, ...], ...] = ()

    @property
    def at_risk(self) -> Decimal:
        return self.cost.amount - self.supported


def accepted_total(findings: Iterable[Finding]) -> Decimal:
    """The expense the authority should accept: supported plus exempt."""
    return sum((f.supported for f in findings), ZERO)


def _key(invoice: Invoice) -> str:
    """Which supplier an invoice belongs to: its number, or its name without one."""
    return pin(invoice.supplier_pin) or "name:" + names.canonical(invoice.supplier)


class _Book:
    """The download, indexed for the passes, and which invoice is spent."""

    def __init__(self, invoices: Sequence[Invoice], settings: Settings) -> None:
        self.settings = settings
        self.groups: dict[str, list[Invoice]] = defaultdict(list)
        self.credits: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
        self.label: dict[str, str] = {}
        for inv in sorted(invoices, key=lambda i: (i.day, i.number)):
            key = _key(inv)
            self.label.setdefault(key, inv.supplier)
            if inv.is_credit:
                self.credits[(key, ref(inv.credit_of))] += inv.amount
            else:
                self.groups[key].append(inv)
        self.claimed: dict[int, str] = {}
        self._suppliers: dict[tuple[str, str], tuple[str, ...]] = {}

    def suppliers(self, cost: Cost) -> tuple[str, ...]:
        """The download's suppliers this cost could be from.

        A number the download knows settles it. A number it does not know is a
        typo or a supplier never registered, and the name decides.
        """
        cp = pin(cost.supplier_pin)
        if cp in self.groups:
            return (cp,)
        memo = (cp, cost.supplier)
        if memo not in self._suppliers:
            threshold = self.settings.name_threshold
            self._suppliers[memo] = tuple(
                k
                for k in sorted(self.groups)
                if names.similarity(cost.supplier, self.label[k]) >= threshold
            )
        return self._suppliers[memo]

    def net(self, inv: Invoice) -> Decimal:
        return inv.amount - self.credits[(_key(inv), ref(inv.number))]

    def credited(self, inv: Invoice) -> Decimal:
        return self.credits[(_key(inv), ref(inv.number))]

    def free(self, inv: Invoice) -> bool:
        return id(inv) not in self.claimed

    def window(self, cost: Cost) -> list[Invoice]:
        lo = cost.day - timedelta(days=self.settings.before_days)
        hi = cost.day + timedelta(days=self.settings.after_days)
        return [
            inv
            for key in self.suppliers(cost)
            for inv in self.groups[key]
            if self.free(inv) and lo <= inv.day <= hi
        ]


def _settle(cost: Cost, invs: Sequence[Invoice], book: _Book, basis: str) -> Finding:
    """What a cost is worth once it is matched to these invoices."""
    for inv in invs:
        book.claimed[id(inv)] = cost.id
    numbers = tuple(inv.number for inv in invs)
    buyer = pin(book.settings.buyer_pin)
    if any(pin(inv.buyer_pin) != buyer for inv in invs):
        return Finding(
            cost,
            Status.WRONG_BUYER,
            ZERO,
            numbers,
            basis + "; issued to a different buyer number",
        )
    gross = sum((inv.amount for inv in invs), ZERO)
    net = sum((book.net(inv) for inv in invs), ZERO)
    tolerance = book.settings.tolerance
    supported = cost.amount if net >= cost.amount - tolerance else max(net, ZERO)
    if supported < cost.amount and net < gross:
        return Finding(
            cost,
            Status.CREDITED,
            supported,
            numbers,
            basis + f"; credit notes reduce the invoices by {gross - net}",
        )
    if supported < cost.amount:
        basis += f"; the invoices total {net}, short of the cost"
    return Finding(cost, Status.SUPPORTED, supported, numbers, basis)


def _by_number(cost: Cost, book: _Book) -> Finding | None:
    wanted = ref(cost.invoice_ref)
    if not wanted:
        return None
    named = [
        inv for key in book.suppliers(cost) for inv in book.groups[key] if ref(inv.number) == wanted
    ]
    if not named:
        return None
    free = [inv for inv in named if book.free(inv)]
    if free:
        return _settle(cost, free[:1], book, "supplier and invoice number")
    first = book.claimed[id(named[0])]
    return Finding(
        cost,
        Status.DUPLICATE,
        ZERO,
        (named[0].number,),
        f"invoice {named[0].number} already supports cost {first}",
    )


def _by_amount(cost: Cost, book: _Book) -> Finding | None:
    tolerance = book.settings.tolerance
    fits = [inv for inv in book.window(cost) if abs(book.net(inv) - cost.amount) <= tolerance]
    if not fits:
        return None
    buyer = pin(book.settings.buyer_pin)
    # Prefer an invoice to this buyer, then the nearest date. Equal candidates
    # are interchangeable, so the invoice number breaks the tie for stability.
    best = min(
        fits, key=lambda i: (pin(i.buyer_pin) != buyer, abs((i.day - cost.day).days), i.number)
    )
    return _settle(cost, [best], book, "supplier, amount and date")


def _by_split(cost: Cost, book: _Book) -> Finding | None:
    s = book.settings
    pool = sorted(
        (inv for inv in book.window(cost) if book.net(inv) <= cost.amount + s.tolerance),
        key=lambda i: (abs((i.day - cost.day).days), i.number),
    )[: s.split_candidates]
    fits = [
        group
        for size in range(2, s.max_split + 1)
        for group in combinations(pool, size)
        if abs(sum((book.net(i) for i in group), ZERO) - cost.amount) <= s.tolerance
    ]
    if not fits:
        return None

    def gap(group: tuple[Invoice, ...]) -> Decimal:
        return abs(sum((book.net(i) for i in group), ZERO) - cost.amount)

    # A set that sums closer beats one that only fits inside the tolerance.
    # With thirty invoices a year from one supplier, an unrelated set lands
    # within a shilling of a bill often enough to matter.
    closest = min(gap(g) for g in fits)
    fits = [g for g in fits if gap(g) == closest]
    if len(fits) == 1:
        return _settle(cost, fits[0], book, f"supplier and a sum of {len(fits[0])} invoices")
    return Finding(
        cost,
        Status.REVIEW,
        ZERO,
        basis=f"{len(fits)} different sets of invoices sum to this cost",
        alternatives=tuple(tuple(sorted(i.number for i in g)) for g in fits),
    )


def match(costs: Iterable[Cost], invoices: Sequence[Invoice], settings: Settings) -> list[Finding]:
    """One finding per cost, in date order."""
    book = _Book(invoices, settings)
    ordered = sorted(costs, key=lambda c: (c.day, c.id))
    found: dict[str, Finding] = {}

    def run(step: Callable[[Cost], Finding | None]) -> None:
        for c in ordered:
            if c.id not in found and (f := step(c)) is not None:
                found[c.id] = f

    run(lambda c: _by_number(c, book))
    run(
        lambda c: (
            Finding(c, Status.EXEMPT, c.amount, basis=settings.exempt[c.category])
            if c.category in settings.exempt
            else None
        )
    )
    run(lambda c: _by_amount(c, book))
    run(lambda c: _by_split(c, book))
    run(lambda c: Finding(c, Status.MISSING, ZERO, basis="no e-invoice found"))
    return [found[c.id] for c in ordered]
