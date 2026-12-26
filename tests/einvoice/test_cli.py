# SPDX-License-Identifier: MIT
"""The command an accountant runs, once per client or once for all of them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from consylr.einvoice import cli

LEDGER = (
    "id,date,supplier,supplier_pin,invoice_ref,amount,category\n"
    "c1,2026-03-10,Mlima Ltd,TEST-SUP-0001,INV-1,1000.00,\n"
    "c2,2026-03-11,Ziwa Ltd,TEST-SUP-0002,,250.00,\n"
    "c3,2026-03-12,Bank,,,40.00,bank_charges\n"
)
DOWNLOAD = (
    "invoice_number,date,supplier,supplier_pin,buyer_pin,amount\n"
    "INV-1,2026-03-10,MLIMA LIMITED,TEST-SUP-0001,TEST-BUY-0001,1000.00\n"
    "INV-9,2026-05-10,MLIMA LIMITED,TEST-SUP-0001,TEST-BUY-0001,300.00\n"
)


def client(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "ledger.csv").write_text(LEDGER)
    (folder / "einvoices.csv").write_text(DOWNLOAD)
    (folder / "client.json").write_text(
        json.dumps({"company": "Test Buyer", "country": "KE", "buyer_pin": "TEST-BUY-0001"})
    )
    return folder


def test_check_writes_a_run_and_prints_the_totals(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = client(tmp_path / "acme")
    assert cli.main(["check", str(folder), "--out", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert "KES 1290.00" in out  # authority's method: 40 exempt + min(1250, 1300)
    pack = json.loads((tmp_path / "out" / "evidence.json").read_text())
    assert pack["prediction"]["accepted"] == "1290.00"
    assert pack["unclaimed_invoices"] == ["INV-9"]
    assert (tmp_path / "out" / "letters" / "TEST-SUP-0002.md").exists()


def test_batch_runs_every_client_folder(tmp_path: Path) -> None:
    client(tmp_path / "clients" / "a")
    client(tmp_path / "clients" / "b")
    assert cli.main(["batch", str(tmp_path / "clients"), "--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "a" / "report.md").exists()
    assert (tmp_path / "out" / "b" / "report.md").exists()
    assert "a," in (tmp_path / "out" / "portfolio.csv").read_text()


def test_a_bad_file_is_reported_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = client(tmp_path / "acme")
    (folder / "ledger.csv").write_text("id,date\nc1,2026-01-01\n")
    assert cli.main(["check", str(folder), "--out", str(tmp_path / "out")]) == 2
    assert "amount" in capsys.readouterr().err


def test_the_portfolio_reconciles(tmp_path: Path) -> None:
    import csv
    from decimal import Decimal

    client(tmp_path / "clients" / "a")
    cli.main(["batch", str(tmp_path / "clients"), "--out", str(tmp_path / "out")])
    [row] = list(csv.DictReader((tmp_path / "out" / "portfolio.csv").open()))
    assert Decimal(row["claimed"]) - Decimal(row["accepted"]) == Decimal(row["not_accepted"])
    assert "accepted_line_by_line" in row and "not_supported_line_by_line" in row


def test_exempt_keys_in_client_json_are_folded(tmp_path: Path) -> None:
    folder = client(tmp_path / "acme")
    spec = json.loads((folder / "client.json").read_text())
    spec["exempt"] = {"Staff Welfare": "test rule"}
    (folder / "client.json").write_text(json.dumps(spec))
    (folder / "ledger.csv").write_text(LEDGER + "c4,2026-03-13,Canteen,,,10.00,staff-welfare\n")
    cli.main(["check", str(folder), "--out", str(tmp_path / "out")])
    pack = json.loads((tmp_path / "out" / "evidence.json").read_text())
    assert [f["status"] for f in pack["findings"] if f["cost"] == "c4"] == ["exempt"]


def test_a_broken_client_json_is_reported_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = client(tmp_path / "acme")
    (folder / "client.json").write_text("{not json")
    assert cli.main(["check", str(folder), "--out", str(tmp_path / "out")]) == 2
    assert "client.json" in capsys.readouterr().err
