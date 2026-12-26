# SPDX-License-Identifier: MIT
"""The final check: real ledgers, kept where the builders cannot see them.

The harness reports, per case, whether the predicted accepted total equals the
authority's to the shilling, and by how much it missed. It never prints a record,
a supplier or an amount from the case. That is what lets it run on sealed data
during development without unsealing it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from consylr.einvoice import sealed

LEDGER = "id,date,supplier,supplier_pin,invoice_ref,amount\n" + (
    "c1,2026-03-10,Secret Supplier Ltd,TEST-SUP-0001,INV-1,1000.00\n"
    "c2,2026-03-11,Secret Supplier Ltd,TEST-SUP-0001,,250.00\n"
)
DOWNLOAD = "invoice_number,date,supplier,supplier_pin,buyer_pin,amount\n" + (
    "INV-1,2026-03-10,SECRET SUPPLIER LIMITED,TEST-SUP-0001,TEST-BUY-0001,1000.00\n"
)


def case(root: Path, name: str, accepted: str) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "ledger.csv").write_text(LEDGER)
    (d / "einvoices.csv").write_text(DOWNLOAD)
    (d / "case.json").write_text(
        json.dumps({"country": "KE", "buyer_pin": "TEST-BUY-0001", "accepted_total": accepted})
    )
    return d


def test_a_case_passes_only_on_the_exact_shilling(tmp_path: Path) -> None:
    case(tmp_path / "s", "a", "1000.00")
    case(tmp_path / "s", "b", "1001.00")
    a, b = sealed.evaluate(tmp_path / "s")
    assert a.exact and a.miss == 0
    assert not b.exact and b.miss == -1


def test_the_report_names_no_record_from_the_case(tmp_path: Path) -> None:
    case(tmp_path / "s", "a", "1000.00")
    text = sealed.render(sealed.evaluate(tmp_path / "s"))
    for secret in ("Secret", "SECRET", "TEST-SUP-0001", "INV-1", "250"):
        assert secret not in text


def test_a_case_names_itself_by_digest_not_by_folder(tmp_path: Path) -> None:
    case(tmp_path / "s", "acme-client-name", "1000.00")
    [r] = sealed.evaluate(tmp_path / "s")
    assert "acme" not in sealed.render([r])


def test_sealed_data_inside_a_repository_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    case(tmp_path / "s", "a", "1000.00")
    with pytest.raises(sealed.Unsealed, match="repository"):
        sealed.evaluate(tmp_path / "s")


def test_a_case_that_cannot_be_read_leaks_nothing(tmp_path: Path) -> None:
    d = case(tmp_path / "s", "a", "1000.00")
    (d / "ledger.csv").write_text("id,date,supplier,amount\nc1,2026-03-10,Secret Ltd,SECRET 9\n")
    [r] = sealed.evaluate(tmp_path / "s")
    text = sealed.render([r])
    assert not r.exact and "ledger" in text and "LayoutError" in text
    assert "SECRET" not in text and "Secret" not in text


def test_a_case_applies_its_exempt_overrides(tmp_path: Path) -> None:
    d = case(tmp_path / "s", "a", "1250.00")
    spec = json.loads((d / "case.json").read_text())
    spec["exempt"] = {"special": "test"}
    (d / "case.json").write_text(json.dumps(spec))
    (d / "ledger.csv").write_text(
        "id,date,supplier,supplier_pin,invoice_ref,amount,category\n"
        "c1,2026-03-10,S,TEST-SUP-0001,INV-1,1000.00,\n"
        "c2,2026-03-11,S,TEST-SUP-0001,,250.00,Special\n"
    )
    [r] = sealed.evaluate(tmp_path / "s")
    assert r.exact
