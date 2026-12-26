# SPDX-License-Identifier: MIT
"""The synthetic company year: deterministic, complete, and true by construction.

A generator whose truth the matcher only mostly agrees with is a generator nobody
can debug against, so agreement is asserted per seed and the accepted total to
the cent. Made-up years find bugs; they never stand in for the sealed real ones.
"""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest

from consylr.einvoice.match import Settings, Status, accepted_total, match
from consylr.einvoice.synth import EXEMPT, Year, generate, write_csv


def _settings(year: Year) -> Settings:
    return Settings(buyer_pin=year.buyer_pin, exempt={c: "synthetic rule" for c in EXEMPT})


def test_one_seed_is_one_year() -> None:
    assert generate(7) == generate(7)


def test_two_seeds_are_two_years() -> None:
    assert generate(7) != generate(8)


def test_every_status_is_in_a_year() -> None:
    assert set(generate(1).truth.values()) == set(Status)


def test_every_cost_has_a_truth_and_ids_are_unique() -> None:
    year = generate(2)
    ids = [c.id for c in year.costs]
    assert len(ids) == len(set(ids)) == len(year.truth)
    assert set(ids) == set(year.truth)


def test_no_tax_number_could_be_a_real_one() -> None:
    year = generate(3)
    pins = [c.supplier_pin for c in year.costs]
    pins += [i.supplier_pin for i in year.invoices] + [i.buyer_pin for i in year.invoices]
    assert all(p == "" or p.startswith("TEST-") for p in pins)
    assert year.buyer_pin.startswith("TEST-BUY-")


def test_amounts_are_cents_in_a_small_business_range() -> None:
    year = generate(4)
    for c in year.costs:
        assert c.amount == c.amount.quantize(Decimal("0.01"))
        assert Decimal(500) <= c.amount <= Decimal(2_000_000)


def test_most_costs_have_a_payment() -> None:
    year = generate(5)
    assert len(year.payments) >= 0.9 * len(year.costs)
    assert {p.channel for p in year.payments} <= {"bank", "mpesa", "momo"}


@pytest.mark.parametrize("seed", range(20))
def test_the_matcher_reproduces_the_truth(seed: int) -> None:
    year = generate(seed)
    findings = match(year.costs, year.invoices, _settings(year))
    agree = sum(f.status is year.truth[f.cost.id] for f in findings)
    assert agree >= 0.99 * len(findings)


@pytest.mark.parametrize("seed", range(5))
def test_the_accepted_total_is_exact(seed: int) -> None:
    year = generate(seed)
    assert accepted_total(match(year.costs, year.invoices, _settings(year))) == year.accepted


def test_a_year_is_written_with_the_headers_ingest_reads(tmp_path: Path) -> None:
    year = generate(6, costs=60)
    write_csv(year, tmp_path)
    headers = {
        "ledger.csv": "id,date,supplier,supplier_pin,invoice_ref,amount,vat,category,description",
        "einvoices.csv": "invoice_number,date,supplier,supplier_pin,buyer_pin,amount,vat,credit_of",
        "payments.csv": "id,date,payee,amount,reference,channel",
        "truth.csv": "id,status",
    }
    for name, header in headers.items():
        with (tmp_path / name).open(newline="") as f:
            rows = list(csv.reader(f))
        assert ",".join(rows[0]) == header
    with (tmp_path / "ledger.csv").open(newline="") as f:
        assert len(list(csv.DictReader(f))) == len(year.costs)


def test_a_year_plants_instalments_paying_one_invoice() -> None:
    year = generate(5)
    settings = Settings(buyer_pin=year.buyer_pin, exempt={c: "x" for c in EXEMPT})
    paid_by_many = [
        f for f in match(year.costs, year.invoices, settings) if "other cost" in f.basis
    ]
    assert len(paid_by_many) >= 2
