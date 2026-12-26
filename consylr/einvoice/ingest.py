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
import re
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TypeVar

from consylr import money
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
    "credit_of": ("credit of", "original invoice", "original invoice no", "reference invoice"),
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
    folded = {_fold(h): i for i, h in enumerate(header)}
    found: dict[str, int] = {}
    for field in wanted:
        if field in mapping:
            if mapping[field] not in header:
                raise LayoutError(f"the mapping names column {mapping[field]!r} for {field}")
            found[field] = header.index(mapping[field])
            continue
        for alias in ALIASES[field]:
            if alias in folded:
                found[field] = folded[alias]
                break
    missing = [f for f in required if f not in found]
    if missing:
        raise LayoutError(
            f"no column for {', '.join(missing)}; the columns are {', '.join(header)}. "
            "Name them in a mapping file."
        )
    return found


def _rows(
    path: Path, wanted: tuple[str, ...], required: tuple[str, ...], mapping: Mapping[str, str]
) -> Iterator[tuple[int, dict[str, str]]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header is None:
            raise LayoutError(f"{path.name} is empty")
        cols = _columns([h.strip() for h in header], wanted, required, mapping)
        for number, row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in row):
                continue
            yield number, {f: (row[i].strip() if i < len(row) else "") for f, i in cols.items()}


def amount(text: str) -> Decimal:
    """An amount as an export writes it: separators, currency, brackets."""
    cleaned = text.replace(",", "").replace(" ", "")
    cleaned = re.sub(r"^(KES|KSH|UGX|USH|RWF|TZS|ZMW)", "", cleaned, flags=re.IGNORECASE)
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    value = money.parse(cleaned.strip("()") or "0")
    return -value if negative else value


def day(text: str) -> date:
    """A date, ISO or day-first."""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y"):
        try:
            parsed = time.strptime(text[:10] if fmt == "%Y-%m-%d" else text, fmt)
            return date(parsed.tm_year, parsed.tm_mon, parsed.tm_mday)
        except ValueError:
            continue
    raise ValueError(f"{text!r} is not a date")


T = TypeVar("T")


def _read(path: Path, row: int, field: str, parse: Callable[[str], T], text: str) -> T:
    try:
        return parse(text)
    except (ValueError, ArithmeticError) as e:
        raise LayoutError(f"{path.name} row {row}: {field} {text!r} cannot be read") from e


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
    out = []
    for n, r in _rows(path, wanted, ("id", "date", "supplier", "amount"), mapping or {}):
        out.append(
            Cost(
                id=r["id"],
                day=_read(path, n, "date", day, r["date"]),
                supplier=r["supplier"],
                supplier_pin=r.get("supplier_pin", ""),
                invoice_ref=r.get("invoice_ref", ""),
                amount=_read(path, n, "amount", amount, r["amount"]),
                vat=_read(path, n, "vat", amount, r.get("vat", "")),
                category=r.get("category", "").casefold(),
                description=r.get("description", ""),
            )
        )
    return out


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
    out = []
    for n, r in _rows(path, wanted, required, mapping or {}):
        value = _read(path, n, "amount", amount, r["amount"])
        credit_of = r.get("credit_of", "")
        is_credit = bool(credit_of) or r.get("kind", "").casefold() in _CREDIT_KINDS or value < 0
        out.append(
            Invoice(
                number=r["invoice_number"],
                day=_read(path, n, "date", day, r["date"]),
                supplier=r.get("supplier", ""),
                supplier_pin=r["supplier_pin"],
                buyer_pin=r.get("buyer_pin", ""),
                amount=abs(value),
                vat=abs(_read(path, n, "vat", amount, r.get("vat", ""))),
                credit_of=(credit_of or "UNLINKED") if is_credit else "",
            )
        )
    return out


def payments(path: Path, mapping: Mapping[str, str] | None = None) -> list[Payment]:
    wanted = ("id", "date", "payee", "amount", "reference", "channel")
    out = []
    for n, r in _rows(path, wanted, ("id", "date", "payee", "amount"), mapping or {}):
        out.append(
            Payment(
                id=r["id"],
                day=_read(path, n, "date", day, r["date"]),
                payee=r["payee"],
                amount=_read(path, n, "amount", amount, r["amount"]),
                reference=r.get("reference", ""),
                channel=r.get("channel", "") or "bank",
            )
        )
    return out
