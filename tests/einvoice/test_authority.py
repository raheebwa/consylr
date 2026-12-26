# SPDX-License-Identifier: MIT
"""Predicting the total the authority accepts, by the authority's own method.

KRA validates in aggregate (expense validation guide, s.4.2): local expenses,
less the exempt rows, against eTIMS invoices received with the buyer PIN
correctly captured. A lower claim is allowed. So what it accepts is the exempt
rows plus the lower of the two figures, whatever any single line matched.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from consylr.einvoice import authority, countries
from consylr.einvoice.match import Settings
from consylr.einvoice.records import Cost, Invoice

BUYER = "TEST-BUY-0001"
KE = countries.load("KE")
SETTINGS = Settings(buyer_pin=BUYER, exempt=dict(KE.exempt))


def cost(id: str, amount: str, category: str = "") -> Cost:
    return Cost(id, date(2026, 3, 1), "S", "TEST-SUP-0001", "", Decimal(amount), category=category)


def inv(
    number: str, amount: str, *, buyer: str = BUYER, credit_of: str = "", sup: str = "TEST-SUP-0001"
) -> Invoice:
    return Invoice(number, date(2026, 3, 1), "S", sup, buyer, Decimal(amount), credit_of=credit_of)


def test_kenya_accepts_exempt_rows_plus_the_lower_of_claim_and_etims() -> None:
    p = authority.predict(
        [cost("c1", "1000"), cost("c2", "500"), cost("c3", "70", "bank_charges")],
        [inv("A", "1200")],
        KE,
        SETTINGS,
    )
    assert (p.exempt, p.declared, p.valid_invoices, p.accepted) == (
        Decimal(70),
        Decimal(1500),
        Decimal(1200),
        Decimal(1270),
    )


def test_a_claim_below_etims_is_accepted_whole() -> None:
    p = authority.predict([cost("c1", "1000")], [inv("A", "5000")], KE, SETTINGS)
    assert p.accepted == Decimal(1000)


def test_kenya_drops_duplicates_other_buyers_self_supply_and_credits() -> None:
    p = authority.predict(
        [cost("c1", "100000")],
        [
            inv("A", "1000"),
            inv("A", "1000"),
            inv("B", "400", buyer=""),
            inv("C", "300", sup=BUYER),
            inv("D", "800"),
            inv("CN", "200", credit_of="D"),
        ],
        KE,
        SETTINGS,
    )
    assert p.valid_invoices == Decimal(1600)


def test_a_credit_for_an_invoice_outside_the_download_is_not_subtracted() -> None:
    p = authority.predict(
        [cost("c1", "9000")], [inv("A", "1000"), inv("CN", "200", credit_of="ZZ")], KE, SETTINGS
    )
    assert p.valid_invoices == Decimal(1000)


def test_a_line_validating_country_accepts_the_line_matches() -> None:
    line = replace(KE, validation="line")
    p = authority.predict(
        [cost("c1", "1000"), cost("c2", "500")], [inv("A", "1000")], line, SETTINGS
    )
    assert p.accepted == Decimal(1000)


def test_distinct_invoice_numbers_are_not_deduplicated_into_one() -> None:
    assert authority.valid_invoices([inv("12-3", "100"), inv("1-23", "200")], BUYER) == Decimal(300)


def test_a_credit_without_a_supplier_number_nets_its_unique_original() -> None:
    invoices = [inv("A1", "1000"), inv("CN1", "400", credit_of="A1", sup="")]
    assert authority.valid_invoices(invoices, BUYER) == Decimal(600)


def test_an_exempt_category_is_found_whatever_its_casing() -> None:
    p = authority.predict([cost("c1", "100", "Bank Charges")], [], KE, SETTINGS)
    assert p.accepted == Decimal(100)
