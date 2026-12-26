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

**Order matters only where it must.** In the amount pass a cost with exactly
one candidate invoice is settled first, again and again until none is left, so
a cost with one way to be supported is never robbed by an earlier cost with
two. What remains goes in date order to the nearest invoice. Those candidates
are invoices of one supplier at one amount, which any of the costs could
claim; which cost takes which does not change a total.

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

Exempt categories are settled first. A salary line has no invoice, and it
must not take a supplier's invoice by coincidence of amount or of a number.
Categories are compared folded, so `Bank Charges` is `bank_charges`.

A negative cost is a refund. It reduces the claim, needs no invoice, and is
never a request to a supplier.

**A tax number outranks a name.** A cost that carries a number the download
does not know is matched to another number's invoice only by name. That is a
question for the accountant, so it goes to `REVIEW`, never to `SUPPORTED`.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import combinations

from consylr.einvoice import names
from consylr.einvoice.records import Cost, Invoice, loose_ref, pin, ref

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


_FOLD = re.compile(r"[^0-9a-z]+")


def fold(category: str) -> str:
    """A category as a key: `Bank Charges`, `bank-charges` and `bank_charges` agree."""
    return _FOLD.sub("_", category.casefold()).strip("_")


def exempt_rule(cost: Cost, settings: Settings) -> str | None:
    """The rule that exempts this cost's category, if one does."""
    rules = {fold(k): v for k, v in settings.exempt.items()}
    return rules.get(fold(cost.category))


def credits_by_invoice(invoices: Sequence[Invoice]) -> dict[int, list[Invoice]]:
    """Each credit note, under the `id()` of the invoice it reduces.

    A credit is linked by its original's number within its own supplier number.
    A credit carrying no supplier number is linked by the number alone, only
    where exactly one invoice in the download has it. Anything else stays
    unlinked and reduces nothing, rather than reducing a guess.
    """
    originals: dict[str, list[Invoice]] = defaultdict(list)
    for inv in invoices:
        if not inv.is_credit:
            originals[ref(inv.number)].append(inv)
    out: dict[int, list[Invoice]] = defaultdict(list)
    for cn in invoices:
        if not cn.is_credit:
            continue
        named = originals.get(ref(cn.credit_of), [])
        cp = pin(cn.supplier_pin)
        if cp:
            named = [o for o in named if pin(o.supplier_pin) == cp]
        if len(named) == 1 or (cp and named):
            out[id(named[0])].append(cn)
    return out


def _key(invoice: Invoice) -> str:
    """Which supplier an invoice belongs to: its number, or its name without one."""
    return pin(invoice.supplier_pin) or "name:" + names.canonical(invoice.supplier)


class _Book:
    """The download, indexed for the passes, and which invoice is spent."""

    def __init__(self, invoices: Sequence[Invoice], settings: Settings) -> None:
        self.settings = settings
        self.groups: dict[str, list[Invoice]] = defaultdict(list)
        #: What credit notes take off each invoice, on the comparison basis.
        self.credits: dict[int, Decimal] = defaultdict(lambda: ZERO)
        self.label: dict[str, str] = {}
        for inv in sorted(invoices, key=lambda i: (i.day, i.number)):
            if not inv.is_credit:
                key = _key(inv)
                self.label.setdefault(key, inv.supplier)
                self.groups[key].append(inv)
        for original, notes in credits_by_invoice(invoices).items():
            self.credits[original] = sum((self.base(n) for n in notes), ZERO)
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
        return self.base(inv) - self.credits[id(inv)]

    def target(self, cost: Cost) -> Decimal:
        """A cost's figure on the comparison basis."""
        return cost.amount + cost.vat if self.settings.basis == "gross" else cost.amount

    def free(self, inv: Invoice) -> bool:
        return id(inv) not in self.claimed

    def window(self, cost: Cost) -> list[Invoice]:
        lo = cost.day - timedelta(days=self.settings.before_days)
        hi = cost.day + timedelta(days=self.settings.after_days)
        return [
            inv
            for key in self.suppliers(cost)
            for inv in self.groups[key]
            if self.free(inv) and lo <= inv.day <= hi and self.net(inv) > 0
        ]


def _foreign(cost: Cost, invs: Sequence[Invoice]) -> str | None:
    """The other tax number on these invoices, where the cost carries its own."""
    cp = pin(cost.supplier_pin)
    for inv in invs:
        if cp and pin(inv.supplier_pin) != cp:
            return inv.supplier_pin or "no number"
    return None


def _settle(cost: Cost, invs: Sequence[Invoice], book: _Book, basis: str) -> Finding:
    """What a cost is worth once it is matched to these invoices.

    The tolerance decides that the invoices are this cost's. It never decides
    how much they support: that is at most what they say, to the cent, because
    the total is checked to the shilling.
    """
    for inv in invs:
        book.claimed[id(inv)] = cost.id
    numbers = tuple(inv.number for inv in invs)
    other = _foreign(cost, invs)
    if other is not None:
        return Finding(
            cost,
            Status.REVIEW,
            ZERO,
            numbers,
            f"{basis}; invoice from {other} under a different number from the cost's",
        )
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
    # Short support is translated back into the cost's own terms.
    supported = cost.amount if net >= target else max(net - (target - cost.amount), ZERO)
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
    """Supplier and invoice number, the strongest evidence there is.

    A supplier may reuse a number across years, so of the free invoices with
    this number the one closest in amount, then in date, is taken. A number
    typed without its separator is tried loosely only when the strict key finds
    nothing, and then only an invoice whose amount agrees is taken.
    """
    if not ref(cost.invoice_ref):
        return None
    pool = [inv for key in book.suppliers(cost) for inv in book.groups[key]]
    target = book.target(cost)
    named = [inv for inv in pool if ref(inv.number) == ref(cost.invoice_ref)]
    basis = "supplier and invoice number"
    if not named:
        loose = loose_ref(cost.invoice_ref)
        named = [
            inv
            for inv in pool
            if loose_ref(inv.number) == loose
            and abs(book.net(inv) - target) <= book.settings.tolerance
        ]
        basis = "supplier, invoice number without its separators, and amount"
    if not named:
        return None
    free = [inv for inv in named if book.free(inv)]
    if free:
        best = min(
            free,
            key=lambda i: (abs(book.net(i) - target), abs((i.day - cost.day).days), i.number),
        )
        return _settle(cost, [best], book, basis)
    first = book.claimed[id(named[0])]
    return Finding(
        cost,
        Status.DUPLICATE,
        ZERO,
        (named[0].number,),
        f"invoice {named[0].number} already supports cost {first}",
    )


def _amount_fits(cost: Cost, book: _Book) -> list[Invoice]:
    """Free invoices whose amount is this cost's: after credit notes first, and
    failing that before them, which a part credit then reduces."""
    tolerance = book.settings.tolerance
    target = book.target(cost)
    window = book.window(cost)
    after = [inv for inv in window if abs(book.net(inv) - target) <= tolerance]
    if after:
        return after
    return [
        inv
        for inv in window
        if book.net(inv) < book.base(inv) and abs(book.base(inv) - target) <= tolerance
    ]


def _by_amount(cost: Cost, book: _Book, fits: Sequence[Invoice]) -> Finding:
    buyer = pin(book.settings.buyer_pin)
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
                if o is not cost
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
    if any(_foreign(m, [inv]) for m in members):
        basis += f"; invoice from {inv.supplier_pin or 'no number'} under a different number"
        return [Finding(m, Status.REVIEW, ZERO, (inv.number,), basis) for m in members]
    if pin(inv.buyer_pin) != pin(s.buyer_pin):
        basis += "; issued to a different buyer number"
        return [Finding(m, Status.WRONG_BUYER, ZERO, (inv.number,), basis) for m in members]
    return [Finding(m, Status.SUPPORTED, m.amount, (inv.number,), basis) for m in members]


def match(costs: Iterable[Cost], invoices: Sequence[Invoice], settings: Settings) -> list[Finding]:
    """One finding per cost, in date order. Costs are told apart by position,
    never by id: voucher numbers repeat across journal lines."""
    book = _Book(invoices, settings)
    ordered = sorted(
        costs, key=lambda c: (c.day, c.id, c.amount, c.invoice_ref, c.supplier, c.supplier_pin)
    )
    found: dict[int, Finding] = {}
    slot = {id(c): n for n, c in enumerate(ordered)}

    def open_() -> list[Cost]:
        return [c for n, c in enumerate(ordered) if n not in found]

    def run(step: Callable[[Cost], Finding | None]) -> None:
        for n, c in enumerate(ordered):
            if n not in found and (f := step(c)) is not None:
                found[n] = f

    def exempt(c: Cost) -> Finding | None:
        rule = exempt_rule(c, settings)
        return None if rule is None else Finding(c, Status.EXEMPT, c.amount, basis=rule)

    def refund(c: Cost) -> Finding | None:
        if c.amount > 0:
            return None
        return Finding(c, Status.SUPPORTED, c.amount, basis="a refund reduces the claim")

    run(exempt)
    run(refund)
    run(lambda c: _by_number(c, book))

    # The amount pass: costs with exactly one candidate first, until stable.
    changed = True
    while changed:
        changed = False
        for c in open_():
            fits = _amount_fits(c, book)
            if len(fits) == 1:
                found[slot[id(c)]] = _by_amount(c, book, fits)
                changed = True
    for c in open_():
        if fits := _amount_fits(c, book):
            found[slot[id(c)]] = _by_amount(c, book, fits)

    run(lambda c: _by_split(c, book))
    for c in open_():
        if slot[id(c)] not in found:
            for f in _by_instalments(c, open_(), book):
                found[slot[id(f.cost)]] = f
    run(lambda c: Finding(c, Status.MISSING, ZERO, basis="no e-invoice found"))
    return [found[n] for n in range(len(ordered))]
