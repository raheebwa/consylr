# SPDX-License-Identifier: MIT
"""What a run hands the accountant, every file reconciling to every other.

**One set of findings, many views, and no view computes anything.** The filing
schedule, the summary, the letters and the evidence pack are all written from
the same `Finding`s, so the accepted total in one cannot differ from another.
The authority's own guide warns that its dashboard and its final check can show
different totals. This engine does not add a third disagreement of its own.

Letters go only to suppliers who have something to fix: an invoice never issued
(`MISSING`), or issued to the wrong buyer number (`WRONG_BUYER`). A credited or
duplicate cost is the company's own matter, and `REVIEW` is the accountant's.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from consylr import money
from consylr.einvoice import names
from consylr.einvoice.authority import Prediction
from consylr.einvoice.countries import Country
from consylr.einvoice.ingest import unlinked_credits as ingest_unlinked
from consylr.einvoice.match import Finding, Status
from consylr.einvoice.records import Invoice, Payment, pin, ref

ZERO = Decimal(0)
ASK = (Status.MISSING, Status.WRONG_BUYER)


@dataclass(frozen=True)
class Summary:
    claimed: Decimal
    accepted: Decimal
    at_risk: Decimal
    income_tax_at_risk: Decimal
    vat_at_risk: Decimal
    by_status: Mapping[Status, tuple[int, Decimal]]


def _cents(value: Decimal) -> Decimal:
    return value.quantize(money.CENT, rounding=ROUND_HALF_UP)


def summary(findings: Sequence[Finding], country: Country) -> Summary:
    by: dict[Status, tuple[int, Decimal]] = {s: (0, ZERO) for s in Status}
    for f in findings:
        n, total = by[f.status]
        by[f.status] = (n + 1, total + f.cost.amount)
    claimed = sum((f.cost.amount for f in findings), ZERO)
    accepted = sum((f.supported for f in findings), ZERO)
    vat = sum(
        (f.cost.vat * f.at_risk / f.cost.amount for f in findings if f.cost.amount and f.at_risk),
        ZERO,
    )
    return Summary(
        claimed=claimed,
        accepted=accepted,
        at_risk=claimed - accepted,
        income_tax_at_risk=_cents(
            (claimed - accepted) * country.income_tax_rate if country.disallows_income_tax else ZERO
        ),
        vat_at_risk=_cents(vat),
        by_status=by,
    )


def supplier_key(f: Finding) -> str:
    return pin(f.cost.supplier_pin) or names.canonical(f.cost.supplier).replace(" ", "-")


def letters(
    findings: Sequence[Finding], country: Country, *, company: str, buyer_pin: str
) -> dict[str, str]:
    """One request per supplier that has something to fix, keyed by supplier."""
    grouped: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        if f.status in ASK:
            grouped[supplier_key(f)].append(f)
    out = {}
    for _, items in sorted(grouped.items()):
        name = items[0].cost.supplier
        # Grouped by the normalised number, named by the number as written, so
        # the file is one the accountant recognises.
        key = items[0].cost.supplier_pin.strip() or supplier_key(items[0])
        lines = [
            f"Dear {name},",
            "",
            (
                f"We are reconciling our purchases with the {country.system} records for "
                f"{company} (buyer number {buyer_pin}). The purchases below have no valid "
                "e-invoice in those records, and we cannot claim them without one."
            ),
            "",
            "| Date | Your reference | Amount | What we need |",
            "|---|---|---|---|",
        ]
        for f in items:
            need = (
                f"a fresh e-invoice to buyer number {buyer_pin}"
                if f.status is Status.WRONG_BUYER
                else "an e-invoice to our buyer number"
            )
            lines.append(
                f"| {f.cost.day.isoformat()} | {f.cost.invoice_ref or '-'} | "
                f"{country.currency} {money.canonical(f.cost.amount)} | {need} |"
            )
        total = sum((f.cost.amount for f in items), ZERO)
        lines += [
            "",
            f"Total: {country.currency} {money.canonical(total)}.",
            "",
            (
                "Please issue the invoices, or tell us the invoice numbers if they were issued "
                "under a different reference."
            ),
            "",
            "Thank you,",
            company,
        ]
        out[key] = "\n".join(lines) + "\n"
    return out


def unclaimed(
    findings: Sequence[Finding], invoices: Sequence[Invoice], buyer_pin: str
) -> list[str]:
    """Invoices to this buyer that no cost claims: a missed deduction, or an
    invoice issued to the wrong company.

    Keyed by supplier and number, because two suppliers both number from 1. A
    finding names its invoices by number only, so a claimed number is taken to
    be the cost's own supplier's where that supplier has it, and every
    supplier's otherwise: an unclaimed invoice hidden is a smaller error than
    one reported that a cost already relies on.
    """
    owners: dict[str, set[str]] = defaultdict(set)
    for i in invoices:
        if not i.is_credit:
            owners[ref(i.number)].add(pin(i.supplier_pin))
    used: set[tuple[str, str]] = set()
    for f in findings:
        own = pin(f.cost.supplier_pin)
        for n in f.invoices:
            key = ref(n)
            pins = {own} if own in owners[key] else owners[key]
            used.update((p, key) for p in pins)
    buyer = pin(buyer_pin)
    return [
        i.number
        for i in invoices
        if not i.is_credit
        and pin(i.buyer_pin) == buyer
        and (pin(i.supplier_pin), ref(i.number)) not in used
    ]


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "supplier"


def _finding_json(f: Finding) -> dict[str, object]:
    return {
        "cost": f.cost.id,
        "date": f.cost.day.isoformat(),
        "supplier": f.cost.supplier,
        "supplier_pin": f.cost.supplier_pin,
        "invoice_ref": f.cost.invoice_ref,
        "source": f.cost.source,
        "claimed": money.canonical(f.cost.amount),
        "status": f.status.value,
        "accepted": money.canonical(f.supported),
        "at_risk": money.canonical(f.at_risk),
        "invoices": list(f.invoices),
        "basis": f.basis,
        "alternatives": [list(a) for a in f.alternatives],
    }


def write(
    findings: Sequence[Finding],
    country: Country,
    folder: Path,
    *,
    company: str,
    buyer_pin: str,
    inputs: Mapping[str, bytes],
    invoices: Sequence[Invoice] = (),
    prediction: Prediction | None = None,
    unbooked: Sequence[Payment] = (),
) -> Summary:
    """Write the report, the filing schedule, the letters and the evidence pack."""
    s = summary(findings, country)
    (folder / "filing").mkdir(parents=True, exist_ok=True)
    (folder / "letters").mkdir(exist_ok=True)

    fields = ["cost", "date", "supplier", "supplier_pin", "invoice_ref", "claimed", "status"]
    fields += ["accepted", "at_risk", "invoices", "basis"]
    with (folder / "filing" / "expenses.csv").open("w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for f in findings:
            row = _finding_json(f)
            row["invoices"] = " ".join(f.invoices)
            w.writerow(row)
    with (folder / "filing" / "add_back.csv").open("w", newline="", encoding="utf-8") as h:
        plain = csv.writer(h)
        plain.writerow(["cost", "date", "supplier", "status", "add_back"])
        for f in findings:
            if f.at_risk:
                plain.writerow(
                    [
                        f.cost.id,
                        f.cost.day.isoformat(),
                        f.cost.supplier,
                        f.status.value,
                        money.canonical(f.at_risk),
                    ]
                )

    # A file name is a slug of the supplier's number: letters, digits and
    # hyphens. A PIN with a slash in it, or a `..`, must not pick the path.
    taken: set[str] = set()
    for key, text in letters(findings, country, company=company, buyer_pin=buyer_pin).items():
        name, n = _slug(key), 1
        while name.casefold() in taken:
            n += 1
            name = f"{_slug(key)}-{n}"
        taken.add(name.casefold())
        (folder / "letters" / f"{name}.md").write_text(text, encoding="utf-8")
    loose = ingest_unlinked(invoices)

    pack = {
        "country": country.code,
        "rules": {"income_tax_rate": str(country.income_tax_rate), "sources": country.sources},
        "inputs": {n: "sha256:" + hashlib.sha256(b).hexdigest() for n, b in inputs.items()},
        "summary": {
            "claimed": money.canonical(s.claimed),
            "accepted": money.canonical(s.accepted),
            "at_risk": money.canonical(s.at_risk),
            "income_tax_at_risk": money.canonical(s.income_tax_at_risk),
            "vat_at_risk": money.canonical(s.vat_at_risk),
        },
        "prediction": None
        if prediction is None
        else {
            "method": prediction.method,
            "accepted": money.canonical(prediction.accepted),
            "exempt": money.canonical(prediction.exempt),
            "declared": money.canonical(prediction.declared),
            "valid_invoices": money.canonical(prediction.valid_invoices),
        },
        "caveats": list(country.caveats),
        "unclaimed_invoices": unclaimed(findings, invoices, buyer_pin),
        "unlinked_credit_notes": loose,
        "unbooked_payments": [
            {
                "id": p.id,
                "date": p.day.isoformat(),
                "payee": p.payee,
                "amount": money.canonical(p.amount),
            }
            for p in unbooked
        ],
        "findings": [_finding_json(f) for f in findings],
    }
    (folder / "evidence.json").write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
    noun = "credit note names" if loose == 1 else "credit notes name"
    warning = (
        [
            (
                f"**{loose} {noun} no original invoice** and reduce nothing, so the accepted "
                "total may be high by their amount. Name the link column in the mapping as "
                "credit_of."
            )
        ]
        if loose
        else []
    )
    (folder / "report.md").write_text(
        _markdown(s, country, company, prediction, warning), encoding="utf-8"
    )
    return s


def _markdown(
    s: Summary, country: Country, company: str, p: Prediction | None, warning: Sequence[str] = ()
) -> str:
    c = country.currency
    predicted = (
        []
        if p is None
        else [
            f"- Accepted by the authority's own method ({p.method}): {c} {money.canonical(p.accepted)}"
        ]
    )
    rows = [
        f"| {status.value} | {n} | {c} {money.canonical(total)} |"
        for status, (n, total) in s.by_status.items()
    ]
    return "\n".join(
        [
            f"# {company}: expenses against {country.system}",
            "",
            *[f"{w}\n" for w in warning],
            f"- Claimed: {c} {money.canonical(s.claimed)}",
            *predicted,
            f"- Accepted line by line: {c} {money.canonical(s.accepted)}",
            f"- Not accepted: {c} {money.canonical(s.at_risk)}",
            (
                f"- Income tax at risk line by line ({s_rate(country)}): "
                f"{c} {money.canonical(s.income_tax_at_risk)}"
            ),
            f"- VAT at risk on those costs: {c} {money.canonical(s.vat_at_risk)}",
            "",
            "| Status | Costs | Amount |",
            "|---|---|---|",
            *rows,
            "",
            "## Not yet established",
            "",
            *[f"- {x}" for x in country.caveats],
            "",
        ]
    )


def s_rate(country: Country) -> str:
    return f"{country.income_tax_rate * 100:f}".rstrip("0").rstrip(".") + "%"
