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
