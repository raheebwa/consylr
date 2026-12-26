# SPDX-License-Identifier: MIT
"""Reading costs, payments and e-invoices from the files an accountant has."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from consylr.einvoice import ingest


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_canonical_ledger_layout_reads_into_costs(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "ledger.csv",
        "id,date,supplier,supplier_pin,invoice_ref,amount,vat,category,description\n"
        "c1,2026-03-10,Mlima Ltd,TEST-SUP-0001,INV-1,1000.00,160.00,stationery,paper\n",
    )
    [c] = ingest.costs(path)
    assert (c.id, c.day, c.amount, c.vat, c.category) == (
        "c1",
        date(2026, 3, 10),
        Decimal("1000.00"),
        Decimal("160.00"),
        "stationery",
    )


def test_headers_are_found_by_their_common_names(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "download.csv",
        "Invoice No.,Invoice Date,Supplier Name,Supplier PIN,Buyer PIN,Total Amount,Tax Amount\n"
        'INV-1,10/03/2026,MLIMA LIMITED,TEST-SUP-0001,TEST-BUY-0001,"1,160.00",160.00\n',
    )
    [i] = ingest.invoices(path)
    assert (i.number, i.day, i.amount, i.buyer_pin) == (
        "INV-1",
        date(2026, 3, 10),
        Decimal("1160.00"),
        "TEST-BUY-0001",
    )


def test_a_file_missing_a_required_column_is_refused_by_name(tmp_path: Path) -> None:
    path = write(tmp_path, "ledger.csv", "id,date,supplier\nc1,2026-03-10,Mlima\n")
    with pytest.raises(ingest.LayoutError, match="amount"):
        ingest.costs(path)


def test_an_unreadable_amount_is_refused_with_its_row(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "ledger.csv",
        "id,date,supplier,amount\nc1,2026-03-10,Mlima,one thousand\n",
    )
    with pytest.raises(ingest.LayoutError, match="row 2"):
        ingest.costs(path)


def test_a_mapping_file_names_columns_the_guesser_does_not_know(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "ledger.csv",
        "Ref,Posted,Vendor,Value\nc1,2026-03-10,Mlima,1000\n",
    )
    mapping = {"id": "Ref", "date": "Posted", "supplier": "Vendor", "amount": "Value"}
    [c] = ingest.costs(path, mapping=mapping)
    assert (c.id, c.supplier, c.amount) == ("c1", "Mlima", Decimal(1000))


def test_a_bracketed_amount_is_negative(tmp_path: Path) -> None:
    path = write(tmp_path, "ledger.csv", "id,date,supplier,amount\nc1,2026-03-10,M,(250.00)\n")
    [c] = ingest.costs(path)
    assert c.amount == Decimal("-250.00")


def test_payments_read(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "payments.csv",
        "id,date,payee,amount,reference,channel\np1,2026-03-11,Mlima,1000,INV-1,mpesa\n",
    )
    [p] = ingest.payments(path)
    assert (p.id, p.channel, p.amount) == ("p1", "mpesa", Decimal(1000))


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("1.234,56", "1234.56"),
        ("1 234,56", "1234.56"),
        ("12,50", "12.50"),
        ("1,234.56", "1234.56"),
        ("1,234", "1234"),
        ("KES 1,000.00", "1000.00"),
    ],
)
def test_comma_and_dot_decimals_are_both_read(written: str, value: str) -> None:
    assert ingest.amount(written) == Decimal(value)


@pytest.mark.parametrize("written", ["NaN", "inf", "-Infinity", "1.234.567,8,9"])
def test_a_non_amount_is_refused(written: str) -> None:
    with pytest.raises(ValueError):
        ingest.amount(written)


def test_a_category_is_folded_to_a_rule_key(tmp_path: Path) -> None:
    path = write(
        tmp_path, "l.csv", "id,date,supplier,amount,category\nc1,2026-03-10,M,5,Bank Charges\n"
    )
    [c] = ingest.costs(path)
    assert c.category == "bank_charges"


def test_a_month_first_file_is_refused_and_names_date_format(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "l.csv",
        "id,date,supplier,amount\nc1,03/10/2026,M,5\nc2,03/25/2026,M,5\n",
    )
    with pytest.raises(ingest.LayoutError, match="date_format"):
        ingest.costs(path)


def test_a_date_format_in_the_mapping_reads_month_first(tmp_path: Path) -> None:
    path = write(tmp_path, "l.csv", "id,date,supplier,amount\nc1,03/25/2026,M,5\n")
    [c] = ingest.costs(path, mapping={"date_format": "%m/%d/%Y"})
    assert c.day == date(2026, 3, 25)


def test_a_semicolon_file_is_read(tmp_path: Path) -> None:
    path = write(tmp_path, "l.csv", "id;date;supplier;amount\nc1;2026-03-10;M;1.234,56\n")
    [c] = ingest.costs(path)
    assert c.amount == Decimal("1234.56")


def test_a_cp1252_file_is_read(tmp_path: Path) -> None:
    path = tmp_path / "l.csv"
    path.write_bytes("id,date,supplier,amount\nc1,2026-03-10,Caf\xe9 Ltd,5\n".encode("cp1252"))
    [c] = ingest.costs(path)
    assert c.supplier == "Café Ltd"


def test_two_columns_for_one_field_are_refused_by_name(tmp_path: Path) -> None:
    path = write(tmp_path, "l.csv", "id,date,supplier,amount,Total\nc1,2026-03-10,M,5,6\n")
    with pytest.raises(ingest.LayoutError, match="amount.*Total|Total.*amount"):
        ingest.costs(path)


def test_unlinked_credit_notes_are_counted(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "e.csv",
        "invoice_number,date,supplier_pin,amount\nA,2026-03-10,P1,100\nCN,2026-03-11,P1,-40\n",
    )
    assert ingest.unlinked_credits(ingest.invoices(path)) == 1


def test_a_credit_note_link_is_found_under_its_common_names(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "e.csv",
        "Invoice No,Date,Supplier PIN,Amount,Original Invoice Number\n"
        "A1,2026-03-09,P1,1000,\nCN1,2026-03-20,P1,-400,A1\n",
    )
    assert [i.credit_of for i in ingest.invoices(path)] == ["", "A1"]
