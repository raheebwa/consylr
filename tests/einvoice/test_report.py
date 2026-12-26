# SPDX-License-Identifier: MIT
"""What a run hands the accountant: tax at risk, supplier letters, files."""

from __future__ import annotations

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from consylr.einvoice import report
from consylr.einvoice.countries import Country
from consylr.einvoice.match import Finding, Status
from consylr.einvoice.records import Cost

COUNTRY = Country(
    code="XX",
    name="Testland",
    currency="TST",
    income_tax_rate=Decimal("0.30"),
    vat_rate=Decimal("0.16"),
    system="test e-invoicing",
    exempt={"bank_charges": "test rule 1"},
    sources=("https://example.invalid/rule",),
)


def finding(id: str, status: Status, amount: str, supported: str, *, vat: str = "0") -> Finding:
    c = Cost(
        id=id,
        day=date(2026, 3, 10),
        supplier=f"Supplier {id[-1]}",
        supplier_pin=f"TEST-SUP-000{id[-1]}",
        invoice_ref=f"R-{id}",
        amount=Decimal(amount),
        vat=Decimal(vat),
    )
    return Finding(c, status, Decimal(supported), (), "test")


FINDINGS = [
    finding("c1", Status.SUPPORTED, "1000", "1000"),
    finding("c2", Status.MISSING, "500", "0", vat="80"),
    finding("c3", Status.WRONG_BUYER, "200", "0"),
    finding("c4", Status.EXEMPT, "50", "50"),
    finding("c5", Status.MISSING, "100", "0"),
]


def test_tax_at_risk_is_the_rate_on_what_is_not_accepted() -> None:
    s = report.summary(FINDINGS, COUNTRY)
    assert s.claimed == Decimal(1850)
    assert s.accepted == Decimal(1050)
    assert s.at_risk == Decimal(800)
    assert s.income_tax_at_risk == Decimal("240.00")


def test_vat_at_risk_counts_only_vat_booked_on_unsupported_costs() -> None:
    assert report.summary(FINDINGS, COUNTRY).vat_at_risk == Decimal(80)


def test_the_summary_counts_every_status() -> None:
    by = report.summary(FINDINGS, COUNTRY).by_status
    assert by[Status.MISSING] == (2, Decimal(600))
    assert by[Status.DUPLICATE] == (0, Decimal(0))


def test_one_letter_per_supplier_listing_only_what_it_must_fix() -> None:
    letters = report.letters(FINDINGS, COUNTRY, company="Test Buyer Co", buyer_pin="TEST-BUY-0001")
    assert set(letters) == {"TEST-SUP-0002", "TEST-SUP-0003", "TEST-SUP-0005"}
    assert "R-c2" in letters["TEST-SUP-0002"]
    assert "TEST-BUY-0001" in letters["TEST-SUP-0003"]
    assert "R-c1" not in "".join(letters.values())


def test_a_run_writes_its_files_and_they_reconcile(tmp_path: Path) -> None:
    report.write(
        FINDINGS,
        COUNTRY,
        tmp_path,
        company="Test Buyer Co",
        buyer_pin="TEST-BUY-0001",
        inputs={"ledger.csv": b"x"},
    )
    with (tmp_path / "filing" / "expenses.csv").open() as f:
        rows = list(csv.DictReader(f))
    accepted = sum(Decimal(r["accepted"]) for r in rows)
    pack = json.loads((tmp_path / "evidence.json").read_text())
    assert accepted == Decimal(pack["summary"]["accepted"]) == Decimal(1050)
    assert len(pack["findings"]) == len(FINDINGS)
    assert pack["inputs"]["ledger.csv"].startswith("sha256:")
    assert (tmp_path / "letters" / "TEST-SUP-0002.md").exists()
    assert (tmp_path / "report.md").read_text().count("TST") > 0


def test_no_income_tax_is_priced_where_no_rule_disallows_it() -> None:
    from dataclasses import replace

    s = report.summary(FINDINGS, replace(COUNTRY, disallows_income_tax=False))
    assert s.income_tax_at_risk == Decimal(0)
    assert s.vat_at_risk == Decimal(80)


def test_every_shipped_country_loads_and_names_its_sources() -> None:
    from consylr.einvoice import countries

    assert countries.available() == ["KE", "RW", "TZ", "UG", "ZM"]
    for code in countries.available():
        c = countries.load(code)
        assert c.sources and all(c.exempt.values())


def test_the_rate_is_written_as_a_person_writes_it() -> None:
    assert report.s_rate(COUNTRY) == "30%"


def test_a_letter_file_name_is_safe_whatever_the_pin(tmp_path: Path) -> None:
    from dataclasses import replace as rep

    bad = [
        rep(f, cost=rep(f.cost, supplier_pin=p))
        for f, p in zip(FINDINGS[1:3], ["P051/234X", "../Q9"])
    ]
    report.write(bad, COUNTRY, tmp_path, company="T", buyer_pin="B", inputs={})
    names = sorted(p.name for p in (tmp_path / "letters").iterdir())
    assert len(names) == 2
    assert all(n.endswith(".md") and "/" not in n and ".." not in n for n in names)


def test_an_unclaimed_invoice_is_keyed_by_supplier_and_number() -> None:
    from consylr.einvoice.records import Invoice

    a = Invoice("1", date(2026, 3, 1), "A", "TEST-SUP-0001", "B", Decimal(10))
    b = Invoice("1", date(2026, 3, 1), "B", "TEST-SUP-0009", "B", Decimal(10))
    claimed = Finding(FINDINGS[0].cost, Status.SUPPORTED, Decimal(1000), ("1",), "t")
    assert report.unclaimed([claimed], [a, b], "B") == ["1"]


def test_unlinked_credit_notes_are_warned_of(tmp_path: Path) -> None:
    from consylr.einvoice.records import Invoice

    cn = Invoice("CN", date(2026, 3, 1), "A", "P", "B", Decimal(10), credit_of="UNLINKED")
    report.write(FINDINGS, COUNTRY, tmp_path, company="T", buyer_pin="B", inputs={}, invoices=[cn])
    assert json.loads((tmp_path / "evidence.json").read_text())["unlinked_credit_notes"] == 1
    assert "1 credit note" in (tmp_path / "report.md").read_text()
