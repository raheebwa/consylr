# SPDX-License-Identifier: MIT
"""Reading the files an accountant actually has.

**The authority's download layouts have not been seen yet.** So nothing here
assumes one. Each field is found by the names a column is commonly given, and
a mapping file names any column the list does not know. When a required field
cannot be found, the file is refused with that field's name. A guess about which
column holds the amount is the one guess this engine must never make silently.

A value that cannot be read is refused with its row. Skipping it would change
the year's total without saying so, and the total is what the engine is
checked on.

Dates are day-first when they are not ISO, because that is how Kenya and Uganda
write them. Amounts may carry thousands separators, and an amount in brackets is
negative, as an accounting export writes it.
"""

from __future__ import annotations

import csv
import io
import re
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

from consylr import money
from consylr.einvoice import countries
from consylr.einvoice.countries import Country
from consylr.einvoice.match import Settings
from consylr.einvoice.records import Cost, Invoice, Payment


class LayoutError(ValueError):
    """A file this engine cannot read without guessing."""


#: Every name a column has been seen under, compared without case or punctuation.
ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "line id", "entry no", "voucher no", "transaction id", "doc no"),
    "date": ("date", "invoice date", "transaction date", "posting date", "issue date", "day"),
    "supplier": ("supplier", "supplier name", "vendor", "vendor name", "seller name", "seller"),
    "supplier_pin": (
        "supplier pin",
        "supplier tin",
        "seller pin",
        "seller tin",
        "vendor pin",
        "pin",
        "tin",
    ),
    "buyer_pin": ("buyer pin", "buyer tin", "customer pin", "customer tin", "purchaser pin"),
    "invoice_ref": ("invoice ref", "invoice reference", "supplier invoice no", "bill no", "ref"),
    "invoice_number": (
        "invoice number",
        "invoice no",
        "trader invoice no",
        "cu invoice no",
        "fdn",
        "fiscal document number",
        "receipt number",
    ),
    "amount": ("amount", "total amount", "total", "gross amount", "invoice amount", "value"),
    "vat": ("vat", "vat amount", "tax amount", "tax"),
    "category": ("category", "account", "expense category", "gl account"),
    "description": ("description", "narration", "details", "memo"),
    "credit_of": (
        "credit of",
        "original invoice",
        "original invoice no",
        "original invoice number",
        "reference invoice",
        "relevant invoice number",
        "orginvcno",
        "oriinvoiceno",
    ),
    "kind": ("type", "document type", "invoice type"),
    "payee": ("payee", "beneficiary", "paid to", "counterparty", "recipient"),
    "reference": ("reference", "payment reference", "narration ref"),
    "channel": ("channel", "method", "payment method"),
}

_FOLD = re.compile(r"[^a-z0-9]+")
_CREDIT_KINDS = {"credit", "credit note", "cn", "creditnote"}


def _fold(name: str) -> str:
    return _FOLD.sub(" ", name.casefold()).strip()


def _columns(
    header: list[str],
    wanted: tuple[str, ...],
    required: tuple[str, ...],
    mapping: Mapping[str, str],
) -> dict[str, int]:
    folded: dict[str, int] = {}
    for i, h in enumerate(header):
        folded.setdefault(_fold(h), i)
    found: dict[str, int] = {}
    for field in wanted:
        if field in mapping:
            if mapping[field] not in header:
                raise LayoutError(f"the mapping names column {mapping[field]!r} for {field}")
            found[field] = header.index(mapping[field])
            continue
        hits = [folded[a] for a in ALIASES[field] if a in folded]
        if len(set(hits)) > 1:
            names = " and ".join(repr(header[i]) for i in sorted(set(hits)))
            raise LayoutError(
                f"columns {names} could both be the {field}; name the right one in a mapping file"
            )
        if hits:
            found[field] = hits[0]
    missing = [f for f in required if f not in found]
    if missing:
        raise LayoutError(
            f"no column for {', '.join(missing)}; the columns are {', '.join(header)}. "
            "Name them in a mapping file."
        )
    return found


def _text(path: Path) -> str:
    """The file's text. UTF-8 first; an export from Excel on Windows is cp1252."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def _rows(
    path: Path, wanted: tuple[str, ...], required: tuple[str, ...], mapping: Mapping[str, str]
) -> Iterator[tuple[int, dict[str, str]]]:
    text = _text(path)
    first = text.split("\n", 1)[0]
    # A semicolon export is what a comma-decimal locale writes.
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    header = next(reader, None)
    if header is None:
        raise LayoutError(f"{path.name} is empty")
    cols = _columns([h.strip() for h in header], wanted, required, mapping)
    for number, row in enumerate(reader, start=2):
        if not any(cell.strip() for cell in row):
            continue
        yield number, {f: (row[i].strip() if i < len(row) else "") for f, i in cols.items()}


_COMMA_DECIMAL = re.compile(r"^-?\(?[0-9.\s]*[0-9],[0-9]{2}\)?$")
_DOT_DECIMAL = re.compile(r"^-?\(?[0-9,\s]*[0-9](\.[0-9]+)?\)?$")


def amount(text: str) -> Decimal:
    """An amount as an export writes it: separators, currency, brackets.

    `1,234.56` and `1.234,56` are both read; so is `12,50`, a comma with exactly
    two digits after it and no dot after that. Anything else with both kinds of
    separator is refused, not guessed: a misread separator changes an amount a
    hundredfold, silently.
    """
    cleaned = re.sub(r"^(KES|KSH|UGX|USH|RWF|TZS|ZMW)", "", text.strip(), flags=re.IGNORECASE)
    cleaned = cleaned.strip().replace("\u00a0", " ")
    if not cleaned:
        return Decimal(0)
    if _COMMA_DECIMAL.match(cleaned):
        cleaned = cleaned.replace(".", "").replace(" ", "").replace(",", ".")
    elif _DOT_DECIMAL.match(cleaned):
        cleaned = cleaned.replace(",", "").replace(" ", "")
    else:
        raise ValueError(f"{text!r} is not an amount this engine reads without guessing")
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    value = money.parse(cleaned.strip("()"))
    if not value.is_finite():
        raise ValueError(f"{text!r} is not an amount")
    return -value if negative else value


_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y")


def day(text: str, fmt: str | None = None) -> date:
    """A date, ISO or day-first, or in the format the mapping names."""
    for f in (fmt,) if fmt else _FORMATS:
        try:
            parsed = time.strptime(text[:10] if f == "%Y-%m-%d" else text, f)
            return date(parsed.tm_year, parsed.tm_mon, parsed.tm_mday)
        except ValueError:
            continue
    raise ValueError(f"{text!r} is not a date")


_SLASHED = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}$")


def _check_day_first(path: Path, values: list[str]) -> None:
    """Refuse a month-first file rather than read it day-first.

    `03/10/2026` is 3 October day-first and 10 March month-first, and nothing in
    the cell says which. A second field above 12 settles it for the column.
    """
    for v in values:
        m = _SLASHED.match(v)
        if m and int(m.group(2)) > 12 >= int(m.group(1)):
            raise LayoutError(
                f"{path.name} writes dates month-first ({v!r}); set date_format in the mapping, "
                'for example "%m/%d/%Y"'
            )


def _dates(
    path: Path, rows: list[tuple[int, dict[str, str]]], mapping: Mapping[str, str]
) -> str | None:
    fmt = mapping.get("date_format")
    if not fmt:
        _check_day_first(path, [r["date"] for _, r in rows])
    return fmt


def category(text: str) -> str:
    """A category as a rule key: `Bank Charges` and `bank-charges` are `bank_charges`."""
    return re.sub(r"[\s-]+", "_", text.strip().casefold())


T = TypeVar("T")


def _read(path: Path, row: int, field: str, parse: Callable[[str], T], text: str) -> T:
    try:
        return parse(text)
    except (ValueError, ArithmeticError) as e:
        raise LayoutError(f"{path.name} row {row}: {field} {text!r} cannot be read") from e


UNLINKED = "UNLINKED"


def _read_dated(
    path: Path,
    wanted: tuple[str, ...],
    required: tuple[str, ...],
    mapping: Mapping[str, str],
) -> tuple[list[tuple[int, dict[str, str]]], Callable[[str], date]]:
    rows = list(_rows(path, wanted, required, mapping))
    fmt = _dates(path, rows, mapping)
    return rows, lambda text: day(text, fmt)


def costs(path: Path, mapping: Mapping[str, str] | None = None) -> list[Cost]:
    wanted = (
        "id",
        "date",
        "supplier",
        "supplier_pin",
        "invoice_ref",
        "amount",
        "vat",
        "category",
        "description",
    )
    rows, when = _read_dated(path, wanted, ("id", "date", "supplier", "amount"), mapping or {})
    return [
        Cost(
            id=r["id"],
            day=_read(path, n, "date", when, r["date"]),
            supplier=r["supplier"],
            supplier_pin=r.get("supplier_pin", ""),
            invoice_ref=r.get("invoice_ref", ""),
            amount=_read(path, n, "amount", amount, r["amount"]),
            vat=_read(path, n, "vat", amount, r.get("vat", "")),
            category=category(r.get("category", "")),
            description=r.get("description", ""),
        )
        for n, r in rows
    ]


def invoices(path: Path, mapping: Mapping[str, str] | None = None) -> list[Invoice]:
    wanted = (
        "invoice_number",
        "date",
        "supplier",
        "supplier_pin",
        "buyer_pin",
        "amount",
        "vat",
        "credit_of",
        "kind",
    )
    required = ("invoice_number", "date", "supplier_pin", "amount")
    rows, when = _read_dated(path, wanted, required, mapping or {})
    out = []
    for n, r in rows:
        value = _read(path, n, "amount", amount, r["amount"])
        credit_of = r.get("credit_of", "")
        is_credit = bool(credit_of) or r.get("kind", "").casefold() in _CREDIT_KINDS or value < 0
        out.append(
            Invoice(
                number=r["invoice_number"],
                day=_read(path, n, "date", when, r["date"]),
                supplier=r.get("supplier", ""),
                supplier_pin=r["supplier_pin"],
                buyer_pin=r.get("buyer_pin", ""),
                amount=abs(value),
                vat=abs(_read(path, n, "vat", amount, r.get("vat", ""))),
                credit_of=(credit_of or UNLINKED) if is_credit else "",
            )
        )
    return out


def unlinked_credits(invoices: Iterable[Invoice]) -> int:
    """Credit notes whose original invoice the download did not name.

    They reduce nothing, so the accepted total may be high by their amount. The
    count is reported rather than hidden; a mapping naming the link column
    fixes it.
    """
    return sum(1 for i in invoices if i.credit_of == UNLINKED)


def payments(path: Path, mapping: Mapping[str, str] | None = None) -> list[Payment]:
    wanted = ("id", "date", "payee", "amount", "reference", "channel")
    rows, when = _read_dated(path, wanted, ("id", "date", "payee", "amount"), mapping or {})
    return [
        Payment(
            id=r["id"],
            day=_read(path, n, "date", when, r["date"]),
            payee=r["payee"],
            amount=_read(path, n, "amount", amount, r["amount"]),
            reference=r.get("reference", ""),
            channel=r.get("channel", "") or "bank",
        )
        for n, r in rows
    ]


@dataclass(frozen=True)
class Client:
    """Everything one run reads from a client or case folder, read one way."""

    company: str
    country: Country
    costs: list[Cost]
    invoices: list[Invoice]
    payments: list[Payment]
    settings: Settings


def prepare(folder: Path, spec: Mapping[str, Any]) -> Client:
    """Read a folder for a run. `consylr-einvoice check` and the sealed check
    both come through here, so the two cannot read one folder two ways."""
    country = countries.load(spec["country"])
    mapping = spec.get("mapping", {})
    exempt = {**country.exempt, **{category(k): v for k, v in spec.get("exempt", {}).items()}}
    paid = (
        payments(folder / "payments.csv", mapping.get("payments"))
        if (folder / "payments.csv").exists()
        else []
    )
    return Client(
        company=spec.get("company", ""),
        country=country,
        costs=costs(folder / "ledger.csv", mapping.get("ledger")),
        invoices=invoices(folder / "einvoices.csv", mapping.get("einvoices")),
        payments=paid,
        settings=Settings(buyer_pin=spec["buyer_pin"], exempt=exempt),
    )
