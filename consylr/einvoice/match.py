# SPDX-License-Identifier: MIT
"""Deciding, for every cost in a year, whether an e-invoice supports it.

**Strongest evidence claims first, across the whole year.** An invoice supports
one cost at most. The passes run in order of how much they rest on:

1. supplier number plus invoice number, which is Tally's published method and
   the baseline to beat;
2. supplier, amount and date, for a reference that was typed wrong or never
   typed at all;
3. supplier and a sum of two or more invoices, for a bill the supplier split;
4. supplier and a sum of two or more costs, for one invoice paid in
   instalments or booked as separate lines.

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

**Amounts are compared on one basis.** A ledger is often kept net of VAT while
the download carries gross totals. `Settings.basis` says which: `as_given`
compares the figures as they are, `net` takes VAT off the invoice, and `gross`
puts the cost's VAT back on. What a cost is supported for stays in the cost's
own terms, so the accepted total is always in the ledger's basis.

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
BASES = ("as_given", "net", "gross")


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
    #: The tolerance for a sum of several invoices or several costs. Tighter,
    #: because the chance that some unrelated set lands within a shilling grows
    #: with every combination tried. On made-up years of 2,000 costs, ±1 let
    #: four unrelated invoices support a cost that had none.
    sum_tolerance: Decimal = Decimal("0.05")
    #: How far before the cost an invoice may be dated.
    before_days: int = 90
    #: How far after the cost a late invoice may be dated.
    after_days: int = 60
    name_threshold: float = 0.88
    max_split: int = 4
    #: Invoices considered for a split, nearest in date first.
    split_candidates: int = 16
    #: Costs considered for instalments of one invoice, nearest in date first.
    instalment_candidates: int = 12
    #: `as_given`, `net` (invoice less its VAT) or `gross` (cost plus its VAT).
    basis: str = "as_given"

    def __post_init__(self) -> None:
        if self.basis not in BASES:
            raise ValueError(f"basis {self.basis!r} is not one of {', '.join(BASES)}")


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
        #: What credit notes take off each invoice, on the comparison basis.
        self.credits: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
        self.label: dict[str, str] = {}
        for inv in sorted(invoices, key=lambda i: (i.day, i.number)):
            key = _key(inv)
            self.label.setdefault(key, inv.supplier)
            if inv.is_credit:
                self.credits[(key, ref(inv.credit_of))] += self.base(inv)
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

    def base(self, inv: Invoice) -> Decimal:
        """An invoice's figure on the comparison basis, before credit notes."""
        return inv.amount - inv.vat if self.settings.basis == "net" else inv.amount

    def net(self, inv: Invoice) -> Decimal:
        """An invoice's figure on the comparison basis, after credit notes."""
        return self.base(inv) - self.credits[(_key(inv), ref(inv.number))]

    def target(self, cost: Cost) -> Decimal:
        """A cost's figure on the comparison basis."""
        return cost.amount + cost.vat if self.settings.basis == "gross" else cost.amount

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
    gross = sum((book.base(inv) for inv in invs), ZERO)
    net = sum((book.net(inv) for inv in invs), ZERO)
    target = book.target(cost)
    tolerance = book.settings.tolerance
    # Short support is translated back into the cost's own terms.
    supported = (
        cost.amount if net >= target - tolerance else max(net - (target - cost.amount), ZERO)
    )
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
    target = book.target(cost)
    fits = [inv for inv in book.window(cost) if abs(book.net(inv) - target) <= tolerance]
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
    target = book.target(cost)
    pool = sorted(
        (inv for inv in book.window(cost) if book.net(inv) <= target + s.tolerance),
        key=lambda i: (abs((i.day - cost.day).days), i.number),
    )[: s.split_candidates]
    fits = [
        group
        for size in range(2, s.max_split + 1)
        for group in combinations(pool, size)
        if abs(sum((book.net(i) for i in group), ZERO) - target) <= s.sum_tolerance
    ]
    if not fits:
        return None

    def gap(group: tuple[Invoice, ...]) -> Decimal:
        return abs(sum((book.net(i) for i in group), ZERO) - target)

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


def _by_instalments(cost: Cost, open_costs: Sequence[Cost], book: _Book) -> list[Finding]:
    """This cost and up to three others of the supplier's that together pay one
    free invoice: instalments, or a bill booked as separate lines.

    Only open costs take part, so a cost any stronger pass settled is never
    pulled into a group. The same rules as a split apply: the closest sum wins,
    and two equally close groups go to review rather than to a guess.
    """
    s = book.settings
    keys = set(book.suppliers(cost))
    fits: list[tuple[Invoice, tuple[Cost, ...]]] = []
    for inv in book.window(cost):
        value = book.net(inv)
        if value <= book.target(cost) + s.tolerance:
            continue
        lo = inv.day - timedelta(days=s.after_days)
        hi = inv.day + timedelta(days=s.before_days)
        others = sorted(
            (
                o
                for o in open_costs
                if o.id != cost.id
                and lo <= o.day <= hi
                and book.target(o) < value
                and keys & set(book.suppliers(o))
            ),
            key=lambda o: (abs((o.day - inv.day).days), o.id),
        )[: s.instalment_candidates]
        for size in range(1, s.max_split):
            for group in combinations(others, size):
                members = (cost, *group)
                if abs(sum((book.target(m) for m in members), ZERO) - value) <= s.sum_tolerance:
                    fits.append((inv, members))
    if not fits:
        return []

    def gap(fit: tuple[Invoice, tuple[Cost, ...]]) -> Decimal:
        inv, members = fit
        return abs(sum((book.target(m) for m in members), ZERO) - book.net(inv))

    closest = min(gap(f) for f in fits)
    fits = [f for f in fits if gap(f) == closest]
    if len(fits) > 1:
        return [
            Finding(
                cost,
                Status.REVIEW,
                ZERO,
                basis=f"{len(fits)} different sets of costs pay one invoice with this cost",
                alternatives=tuple(
                    (inv.number, *sorted(m.id for m in members)) for inv, members in fits
                ),
            )
        ]
    inv, members = fits[0]
    others_n = len(members) - 1
    basis = f"with {others_n} other cost{'s' if others_n > 1 else ''}, one invoice"
    book.claimed[id(inv)] = cost.id
    if pin(inv.buyer_pin) != pin(s.buyer_pin):
        basis += "; issued to a different buyer number"
        return [Finding(m, Status.WRONG_BUYER, ZERO, (inv.number,), basis) for m in members]
    return [Finding(m, Status.SUPPORTED, m.amount, (inv.number,), basis) for m in members]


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
    for c in ordered:
        if c.id not in found:
            open_costs = [o for o in ordered if o.id not in found]
            for f in _by_instalments(c, open_costs, book):
                found[f.cost.id] = f
    run(lambda c: Finding(c, Status.MISSING, ZERO, basis="no e-invoice found"))
    return [found[c.id] for c in ordered]
