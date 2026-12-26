# SPDX-License-Identifier: MIT
"""A made-up company year whose answer is known because it was built that way.

Real ledgers are the only test that counts, and they stay sealed. This exists to
find bugs before they reach one: every case the engine claims to handle is
planted here on purpose, with the status it must get and the amount the
authority should accept. When the matcher disagrees with the truth here, one of
the two is wrong, and the construction says which.

**Truth is decided when a case is planted, never inferred afterwards.** The
generator does not run the matcher to label its own output. A label derived from
the thing under test agrees with it by definition and finds nothing.

**Coincidence is designed out, not hoped away.** Supplier names are drawn and
then checked pairwise with the matcher's own similarity, so that no two
suppliers are confusable and every misspelling is still recognisably its own
supplier. Without that, a case labelled `MISSING` could be matched to another
supplier's invoice, and the disagreement would be the generator's fault while
looking like the matcher's. The one deliberately ambiguous case, a bill that two
different pairs of invoices both sum to, is labelled `REVIEW`.

Every name is invented, and every tax number is `TEST-...`, per CONTRIBUTING.md.
"""

from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from consylr.einvoice import names
from consylr.einvoice.match import Status
from consylr.einvoice.records import Cost, Invoice, Payment, ref

CENT = Decimal("0.01")
ZERO = Decimal(0)
START = date(2026, 1, 1)

#: Categories the generator books as exempt. A test or a caller maps each to the
#: rule that exempts it; the generator only promises to use these and no others.
EXEMPT = ("emoluments", "bank_charges", "interest")

#: Standard VAT rate per country, used only to fill the VAT column plausibly.
VAT_RATE = {
    "KE": Decimal("0.16"),
    "UG": Decimal("0.18"),
    "RW": Decimal("0.18"),
    "TZ": Decimal("0.18"),
    "ZM": Decimal("0.16"),
}

_FIRST = [
    "Mlima",
    "Ziwa",
    "Baraka",
    "Upendo",
    "Neema",
    "Tumaini",
    "Jabali",
    "Kilele",
    "Pwani",
    "Nyota",
    "Amani",
    "Faraja",
    "Bahati",
    "Kesho",
    "Imara",
    "Wema",
    "Zawadi",
    "Mvua",
    "Simba",
    "Tembo",
    "Kifaru",
    "Twiga",
    "Chui",
    "Bonde",
    "Kisiwa",
    "Upepo",
    "Radi",
    "Ssanyu",
    "Mirembe",
    "Nkuba",
    "Omukwano",
    "Ekitangaala",
    "Obulungi",
    "Essuubi",
    "Amagezi",
    "Ennyanja",
    "Kasana",
    "Bulungi",
    "Mwangaza",
    "Riziki",
    "Fahari",
    "Hodari",
    "Shujaa",
    "Tulivu",
    "Msitu",
    "Kijiji",
    "Mvule",
    "Mpingo",
    "Mnazi",
    "Mwembe",
    "Mkuyu",
    "Nsozi",
    "Kibira",
    "Lwazi",
    "Ebiri",
    "Kaweesi",
    "Nalubaale",
    "Ekyalo",
    "Omusana",
    "Enkuba",
    "Ekibira",
    "Obwesigwa",
    "Okwagala",
    "Mwezi",
    "Nuru",
    "Kipepeo",
    "Sungura",
    "Kobe",
    "Pundamilia",
    "Duma",
    "Nyati",
    "Korongo",
    "Mbuni",
    "Ndovu",
    "Kasuku",
    "Tausi",
    "Ngamia",
    "Pomboo",
    "Changa",
    "Uhuru",
    "Umoja",
]
_TRADE = [
    "Stationers",
    "Hardware",
    "Motors",
    "Caterers",
    "Logistics",
    "Electricals",
    "Agrovet",
    "Builders",
    "Pharmacy",
    "Fuels",
    "Security",
    "Cleaners",
    "Tours",
    "Furnishers",
    "Plumbing",
    "Garage",
    "Textiles",
    "Couriers",
    "Printing",
    "Packaging",
    "Ironmongers",
    "Bakers",
    "Laboratories",
    "Interiors",
]
_EXTRA = ("Printers", "General Supplies", "Services", "Traders", "Distributors")
_FORMS = ("Limited", "Ltd", "(K) Limited", "(U) Ltd", "Company Limited", "SMC Ltd")
_EXEMPT_PAYEES = {
    "emoluments": "Staff payroll",
    "bank_charges": "Account service charges",
    "interest": "Overdraft interest",
}

#: Planted case, its weight in a random draw.
_KINDS = {
    "clean": 30,
    "mangled": 8,
    "noref": 12,
    "rounding": 3,
    "late": 6,
    "split": 6,
    "instalments": 4,
    "misnamed": 6,
    "duplicate": 4,
    "credit_full": 3,
    "credit_part": 3,
    "wrong_buyer": 3,
    "exempt": 8,
    "missing_known": 4,
    "missing_unknown": 3,
}

#: Kinds planted first in every year, so every status appears however few
#: costs are asked for.
_EVERY = (
    "clean",
    "instalments",
    "exempt",
    "wrong_buyer",
    "duplicate",
    "credit_full",
    "missing_known",
    "review",
)


@dataclass(frozen=True)
class Year:
    """One company's year: what it booked, what the authority holds, and the truth."""

    buyer_pin: str
    country: str
    costs: list[Cost]
    invoices: list[Invoice]
    payments: list[Payment]
    truth: dict[str, Status]
    accepted: Decimal


@dataclass
class _Supplier:
    pin: str
    legal: str
    #: How the company's own bookkeeper writes the name.
    casual: str
    #: Names for this supplier that a ledger might use with no number.
    variants: tuple[str, ...]
    prefix: str
    category: str
    counter: int
    issues: bool = True

    def number(self) -> str:
        self.counter += 1
        return f"{self.prefix}-{self.counter:05d}"


@dataclass
class _Builder:
    rng: random.Random
    country: str
    buyer_pin: str
    pool: list[_Supplier] = field(default_factory=list)
    costs: list[Cost] = field(default_factory=list)
    invoices: list[Invoice] = field(default_factory=list)
    truth: dict[str, Status] = field(default_factory=dict)
    supported: dict[str, Decimal] = field(default_factory=dict)
    used: set[int] = field(default_factory=set)

    # -- drawing ----------------------------------------------------------------

    def amount(self, low: float = 500, high: float = 2_000_000) -> Decimal:
        """A fresh amount, more than a rounding tolerance from every amount drawn
        before it, so that no two planted cases can fit each other's invoices."""
        while True:
            value = math.exp(self.rng.uniform(math.log(low), math.log(high)))
            drawn = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
            whole = int(drawn)
            if not any(w in self.used for w in range(whole - 3, whole + 4)):
                self.used.add(whole)
                return drawn

    def day(self) -> date:
        return START + timedelta(days=self.rng.randint(14, 300))

    def vat(self, amount: Decimal) -> Decimal:
        rate = VAT_RATE.get(self.country, Decimal("0.16"))
        return (amount * rate / (1 + rate)).quantize(CENT, rounding=ROUND_HALF_UP)

    def trading(self) -> _Supplier:
        return self.rng.choice([s for s in self.pool if s.issues and s.category != "review"])

    def other_buyer(self) -> str:
        if self.rng.random() < 0.5:
            return ""
        while (other := f"TEST-BUY-{self.rng.randint(1, 9999):04d}") == self.buyer_pin:
            pass
        return other

    # -- suppliers --------------------------------------------------------------

    def suppliers(self, count: int) -> None:
        """A pool of suppliers no two of which the matcher could confuse."""
        firsts = list(_FIRST)
        self.rng.shuffle(firsts)
        for first in firsts:
            if len(self.pool) == count:
                break
            for _ in range(4):
                trade = self.rng.choice(_TRADE)
                extra = self.rng.choice(_EXTRA) if self.rng.random() < 0.4 else ""
                stem = f"{first} {trade}" + (f" and {extra}" if extra else "")
                legal = f"{stem} {self.rng.choice(_FORMS)}"
                if all(names.similarity(legal, s.legal) < 0.8 for s in self.pool):
                    break
            else:
                continue
            typo = first[:2] + first[3:] if len(first) >= 5 else first
            variants = (stem, f"{typo} {trade}", f"{first} {trade}".upper())
            n = len(self.pool) + 1
            self.pool.append(
                _Supplier(
                    pin=f"TEST-SUP-{n:04d}",
                    legal=legal,
                    casual=f"{first} {trade} Ltd",
                    variants=variants,
                    prefix=first[:3].upper() + chr(ord("A") + n % 26) + chr(ord("A") + n // 26),
                    category=trade.lower(),
                    counter=self.rng.randint(1, 900),
                )
            )
        if len(self.pool) < count:
            raise ValueError(f"only {len(self.pool)} distinct suppliers could be drawn")
        # A variant must be its own supplier's and nobody else's.
        for s in self.pool:
            s.variants = tuple(
                v
                for v in s.variants
                if names.similarity(v, s.legal) >= 0.92
                and all(names.similarity(v, o.legal) < 0.8 for o in self.pool if o is not s)
            )

    # -- recording --------------------------------------------------------------

    def cost(
        self,
        supplier: _Supplier,
        amount: Decimal,
        day: date,
        status: Status,
        supported: Decimal,
        *,
        ref_: str = "",
        name: str | None = None,
        pin: str | None = None,
        category: str | None = None,
    ) -> Cost:
        c = Cost(
            id=f"L{len(self.costs) + 1:05d}",
            day=day,
            supplier=supplier.casual if name is None else name,
            supplier_pin=supplier.pin if pin is None else pin,
            invoice_ref=ref_,
            amount=amount,
            vat=self.vat(amount),
            category=supplier.category if category is None else category,
            description=f"{supplier.category} purchase",
        )
        self.costs.append(c)
        self.truth[c.id] = status
        self.supported[c.id] = supported
        return c

    def invoice(
        self,
        supplier: _Supplier,
        amount: Decimal,
        day: date,
        *,
        buyer: str | None = None,
        credit_of: str = "",
    ) -> Invoice:
        number = ("CN-" if credit_of else "") + supplier.number()
        inv = Invoice(
            number=number,
            day=day,
            supplier=supplier.legal.upper(),
            supplier_pin=supplier.pin,
            buyer_pin=self.buyer_pin if buyer is None else buyer,
            amount=amount,
            vat=self.vat(amount),
            credit_of=credit_of,
        )
        self.invoices.append(inv)
        return inv

    def mangle(self, number: str) -> str:
        prefix, digits = number.split("-")
        forms = (
            f"{prefix.lower()} {int(digits)}",
            f"{prefix}/{digits[1:]}",
            f"{prefix}{int(digits)}",
            f" {prefix} - {digits} ",
        )
        out = self.rng.choice(forms)
        assert ref(out) == ref(number), (out, number)
        return out

    # -- planted cases ----------------------------------------------------------

    def plant(self, kind: str) -> None:
        rng = self.rng
        s = self.trading()
        amount = self.amount()
        day = self.day()
        before = day - timedelta(days=rng.randint(0, 20))
        S = Status
        if kind == "clean":
            inv = self.invoice(s, amount, before)
            self.cost(s, amount, day, S.SUPPORTED, amount, ref_=inv.number)
        elif kind == "mangled":
            inv = self.invoice(s, amount, before)
            self.cost(s, amount, day, S.SUPPORTED, amount, ref_=self.mangle(inv.number))
        elif kind == "noref":
            self.invoice(s, amount, before)
            self.cost(s, amount, day, S.SUPPORTED, amount)
            # A same-amount invoice from the same supplier, far outside the window.
            if rng.random() < 0.5:
                far = day + timedelta(days=rng.choice((-1, 1)) * rng.randint(130, 200))
                self.invoice(s, amount, far)
        elif kind == "rounding":
            inv = self.invoice(s, amount, before)
            booked = amount + Decimal(rng.choice(("0.40", "-0.30", "0.99", "-0.50")))
            # The tolerance decides the match; support is never more than the
            # invoice, so an over-booked cent is not accepted.
            self.cost(
                s, booked, day, S.SUPPORTED, min(booked, amount), ref_=rng.choice(("", inv.number))
            )
        elif kind == "late":
            self.invoice(s, amount, day + timedelta(days=rng.randint(20, 50)))
            self.cost(s, amount, day, S.SUPPORTED, amount)
        elif kind == "split":
            amount = self.amount(low=3000)
            parts = rng.randint(2, 3)
            cuts = sorted(rng.uniform(0.2, 0.8) for _ in range(parts - 1))
            shares = [b - a for a, b in zip([0.0, *cuts], [*cuts, 1.0], strict=True)]
            pieces = [(amount * Decimal(str(x))).quantize(CENT) for x in shares[:-1]]
            pieces.append(amount - sum(pieces, ZERO))
            for p in pieces:
                self.invoice(s, p, day - timedelta(days=rng.randint(0, 25)))
            self.cost(s, amount, day, S.SUPPORTED, amount)
        elif kind == "instalments":
            # One invoice, paid or booked as two or three costs of the supplier.
            amount = self.amount(low=3000)
            parts = rng.randint(2, 3)
            cuts = sorted(rng.uniform(0.2, 0.8) for _ in range(parts - 1))
            shares = [b - a for a, b in zip([0.0, *cuts], [*cuts, 1.0], strict=True)]
            pieces = [(amount * Decimal(str(x))).quantize(CENT) for x in shares[:-1]]
            pieces.append(amount - sum(pieces, ZERO))
            # A piece must not be confused with any other planted amount either.
            if any(w in self.used for p in pieces for w in range(int(p) - 3, int(p) + 4)):
                self.plant("clean")
                return
            self.used.update(int(p) for p in pieces)
            self.invoice(s, amount, before)
            for p in pieces:
                self.cost(s, p, day + timedelta(days=rng.randint(0, 30)), S.SUPPORTED, p)
        elif kind == "misnamed":
            named = [x for x in self.pool if x.issues and x.variants and x.category != "review"]
            s = rng.choice(named)
            inv = self.invoice(s, amount, before)
            self.cost(
                s,
                amount,
                day,
                S.SUPPORTED,
                amount,
                ref_=rng.choice(("", inv.number)),
                name=rng.choice(s.variants),
                pin="",
            )
        elif kind == "duplicate":
            inv = self.invoice(s, amount, before)
            self.cost(s, amount, day, S.SUPPORTED, amount, ref_=inv.number)
            again = day + timedelta(days=rng.randint(1, 20))
            self.cost(s, amount, again, S.DUPLICATE, ZERO, ref_=self.mangle(inv.number))
        elif kind == "credit_full":
            inv = self.invoice(s, amount, before)
            self.invoice(s, amount, before + timedelta(days=5), credit_of=inv.number)
            self.cost(s, amount, day, S.CREDITED, ZERO, ref_=inv.number)
        elif kind == "credit_part":
            inv = self.invoice(s, amount, before)
            cut = (amount * Decimal(str(rng.uniform(0.2, 0.5)))).quantize(CENT)
            self.invoice(s, cut, before + timedelta(days=5), credit_of=inv.number)
            self.cost(s, amount, day, S.CREDITED, amount - cut, ref_=inv.number)
        elif kind == "wrong_buyer":
            inv = self.invoice(s, amount, before, buyer=self.other_buyer())
            self.cost(s, amount, day, S.WRONG_BUYER, ZERO, ref_=rng.choice(("", inv.number)))
        elif kind == "exempt":
            category = rng.choice(EXEMPT)
            self.cost(
                s,
                amount,
                day,
                S.EXEMPT,
                amount,
                name=_EXEMPT_PAYEES[category],
                pin="",
                category=category,
            )
        elif kind == "missing_known":
            self.cost(s, amount, day, S.MISSING, ZERO)
            # Another supplier's invoice for the same amount, the same week.
            if rng.random() < 0.5:
                decoy = self.rng.choice([x for x in self.pool if not x.issues])
                self.invoice(decoy, amount, before)
        elif kind == "missing_unknown":
            ghost = rng.choice([x for x in self.pool if not x.issues])
            self.cost(ghost, amount, day, S.MISSING, ZERO)
        elif kind == "review":
            [s] = [x for x in self.pool if x.category == "review"]
            whole = Decimal(rng.randint(400, 200_000) * 10)
            for share in ("0.6", "0.4", "0.5", "0.5"):
                self.invoice(s, whole * Decimal(share), day - timedelta(days=rng.randint(0, 25)))
            self.cost(s, whole, day, S.REVIEW, ZERO)
        else:
            raise ValueError(f"no such case: {kind}")


def generate(seed: int, *, costs: int = 400, country: str = "KE") -> Year:
    """A year of about `costs` costs, the same year for the same seed."""
    rng = random.Random(seed)
    b = _Builder(rng, country, f"TEST-BUY-{rng.randint(1, 9999):04d}")
    b.suppliers(max(24, min(60, costs // 7)))
    # Some suppliers never issue to this buyer: unregistered, or decoys whose
    # invoices sit in the download unclaimed. One is kept for the review case.
    for s in b.pool[-max(4, len(b.pool) // 6) :]:
        s.issues = False
    b.pool[0].category = "review"
    for kind in _EVERY:
        b.plant(kind)
    kinds, weights = zip(*_KINDS.items(), strict=True)
    while len(b.costs) < costs:
        b.plant(rng.choices(kinds, weights)[0])
    # Decoys: invoices to this buyer that no cost claims.
    for s in [x for x in b.pool if not x.issues]:
        for _ in range(rng.randint(1, 4)):
            b.invoice(s, b.amount(), b.day())
    payments = [
        Payment(
            id=f"P{n:05d}",
            day=c.day + timedelta(days=rng.randint(0, 5)),
            payee=c.supplier,
            amount=c.amount,
            reference=c.invoice_ref,
            channel=rng.choice(("bank", "bank", "mpesa", "momo")),
        )
        for n, c in enumerate((c for c in b.costs if rng.random() < 0.96), start=1)
    ]
    return Year(
        buyer_pin=b.buyer_pin,
        country=country,
        costs=b.costs,
        invoices=b.invoices,
        payments=payments,
        truth=b.truth,
        accepted=sum(b.supported.values(), ZERO),
    )


def _write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_csv(year: Year, folder: Path) -> None:
    """The year as the four files the engine's ingest reads, plus the truth."""
    folder.mkdir(parents=True, exist_ok=True)
    _write(
        folder / "ledger.csv",
        [
            "id",
            "date",
            "supplier",
            "supplier_pin",
            "invoice_ref",
            "amount",
            "vat",
            "category",
            "description",
        ],
        [
            [
                c.id,
                c.day.isoformat(),
                c.supplier,
                c.supplier_pin,
                c.invoice_ref,
                str(c.amount),
                str(c.vat),
                c.category,
                c.description,
            ]
            for c in year.costs
        ],
    )
    _write(
        folder / "einvoices.csv",
        [
            "invoice_number",
            "date",
            "supplier",
            "supplier_pin",
            "buyer_pin",
            "amount",
            "vat",
            "credit_of",
        ],
        [
            [
                i.number,
                i.day.isoformat(),
                i.supplier,
                i.supplier_pin,
                i.buyer_pin,
                str(i.amount),
                str(i.vat),
                i.credit_of,
            ]
            for i in year.invoices
        ],
    )
    _write(
        folder / "payments.csv",
        ["id", "date", "payee", "amount", "reference", "channel"],
        [
            [p.id, p.day.isoformat(), p.payee, str(p.amount), p.reference, p.channel]
            for p in year.payments
        ],
    )
    _write(
        folder / "truth.csv",
        ["id", "status"],
        [[cid, str(status)] for cid, status in year.truth.items()],
    )
