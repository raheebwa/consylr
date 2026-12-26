# SPDX-License-Identifier: MIT
"""What the matcher decides for each cost, and what it refuses to decide.

Every fixture is invented. Tax numbers take the form `TEST-...` so that none can
be a real taxpayer's, per CONTRIBUTING.md.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from consylr.einvoice.match import Settings, Status, accepted_total, match
from consylr.einvoice.records import Cost, Invoice

BUYER = "TEST-BUY-0001"
SUP = "TEST-SUP-0001"
OTHER = "TEST-SUP-0002"


def cost(
    id: str,
    amount: str,
    *,
    day: date = date(2026, 3, 10),
    supplier: str = "Mlima Stationers Ltd",
    supplier_pin: str = SUP,
    ref: str = "",
    category: str = "",
) -> Cost:
    return Cost(
        id=id,
        day=day,
        supplier=supplier,
        supplier_pin=supplier_pin,
        invoice_ref=ref,
        amount=Decimal(amount),
        category=category,
    )


def invoice(
    number: str,
    amount: str,
    *,
    day: date = date(2026, 3, 9),
    supplier: str = "MLIMA STATIONERS LIMITED",
    supplier_pin: str = SUP,
    buyer_pin: str = BUYER,
    credit_of: str = "",
) -> Invoice:
    return Invoice(
        number=number,
        day=day,
        supplier=supplier,
        supplier_pin=supplier_pin,
        buyer_pin=buyer_pin,
        amount=Decimal(amount),
        credit_of=credit_of,
    )


SETTINGS = Settings(buyer_pin=BUYER, exempt={"bank_charges": "test rule"})


def one(costs: list[Cost], invoices: list[Invoice]) -> tuple[Status, Decimal, Decimal]:
    [f] = match(costs, invoices, SETTINGS)
    return f.status, f.supported, f.at_risk


def test_supplier_number_and_invoice_number_is_support() -> None:
    assert one([cost("c1", "1000", ref="INV-0042")], [invoice("inv 42", "1000")]) == (
        Status.SUPPORTED,
        Decimal(1000),
        Decimal(0),
    )


def test_a_mangled_reference_still_matches_on_supplier_amount_and_date() -> None:
    status, supported, _ = one([cost("c1", "1000", ref="42 march")], [invoice("INV-42", "1000")])
    assert (status, supported) == (Status.SUPPORTED, Decimal(1000))


def test_no_invoice_is_missing_and_all_of_it_is_at_risk() -> None:
    assert one([cost("c1", "1000")], []) == (Status.MISSING, Decimal(0), Decimal(1000))


def test_an_exempt_category_needs_no_invoice() -> None:
    status, _, at_risk = one([cost("c1", "50", category="bank_charges")], [])
    assert (status, at_risk) == (Status.EXEMPT, Decimal(0))


def test_an_invoice_to_another_buyer_is_wrong_buyer_not_support() -> None:
    assert one([cost("c1", "1000", ref="INV-42")], [invoice("INV-42", "1000", buyer_pin="")]) == (
        Status.WRONG_BUYER,
        Decimal(0),
        Decimal(1000),
    )


def test_the_same_invoice_booked_twice_is_one_support_and_one_duplicate() -> None:
    findings = match(
        [cost("c1", "1000", ref="INV-42"), cost("c2", "1000", ref="INV-42")],
        [invoice("INV-42", "1000")],
        SETTINGS,
    )
    assert [f.status for f in findings] == [Status.SUPPORTED, Status.DUPLICATE]
    assert findings[1].at_risk == Decimal(1000)


def test_a_fully_credited_invoice_supports_nothing() -> None:
    assert one(
        [cost("c1", "1000", ref="INV-42")],
        [invoice("INV-42", "1000"), invoice("CN-1", "1000", credit_of="INV-42")],
    ) == (Status.CREDITED, Decimal(0), Decimal(1000))


def test_a_part_credit_supports_what_is_left() -> None:
    assert one(
        [cost("c1", "1000", ref="INV-42")],
        [invoice("INV-42", "1000"), invoice("CN-1", "300", credit_of="INV-42")],
    ) == (Status.CREDITED, Decimal(700), Decimal(300))


def test_a_bill_split_across_invoices_is_supported_by_their_sum() -> None:
    [f] = match(
        [cost("c1", "1000")],
        [invoice("A-1", "600"), invoice("A-2", "400"), invoice("A-3", "250")],
        SETTINGS,
    )
    assert (f.status, f.supported, sorted(f.invoices)) == (
        Status.SUPPORTED,
        Decimal(1000),
        ["A-1", "A-2"],
    )


def test_a_late_invoice_inside_the_window_still_supports() -> None:
    status, *_ = one([cost("c1", "1000")], [invoice("A-1", "1000", day=date(2026, 4, 20))])
    assert status is Status.SUPPORTED


def test_an_invoice_far_outside_the_window_does_not() -> None:
    status, *_ = one([cost("c1", "1000")], [invoice("A-1", "1000", day=date(2027, 3, 1))])
    assert status is Status.MISSING


def test_a_misnamed_supplier_with_no_number_matches_on_name() -> None:
    status, *_ = one(
        [cost("c1", "1000", supplier="Mlima Stationers", supplier_pin="")],
        [invoice("A-1", "1000")],
    )
    assert status is Status.SUPPORTED


def test_a_different_supplier_with_the_same_amount_is_not_a_match() -> None:
    status, *_ = one(
        [cost("c1", "1000", supplier="Ziwa Motors", supplier_pin=OTHER)],
        [invoice("A-1", "1000")],
    )
    assert status is Status.MISSING


def test_two_equally_good_splits_are_sent_for_review_not_guessed() -> None:
    [f] = match(
        [cost("c1", "1000")],
        [
            invoice("A-1", "600"),
            invoice("A-2", "400"),
            invoice("A-3", "500"),
            invoice("A-4", "500"),
        ],
        SETTINGS,
    )
    assert f.status is Status.REVIEW
    assert f.supported == Decimal(0)


def test_an_invoice_supports_one_cost_only() -> None:
    findings = match(
        [cost("c1", "1000"), cost("c2", "1000", day=date(2026, 3, 11))],
        [invoice("A-1", "1000")],
        SETTINGS,
    )
    assert sorted(f.status for f in findings) == sorted([Status.SUPPORTED, Status.MISSING])


def test_a_short_invoice_supports_its_amount_and_the_rest_is_at_risk() -> None:
    assert one([cost("c1", "1000", ref="INV-42")], [invoice("INV-42", "800")]) == (
        Status.SUPPORTED,
        Decimal(800),
        Decimal(200),
    )


def test_a_rounding_difference_inside_tolerance_matches_for_what_the_invoice_says() -> None:
    assert one([cost("c1", "1000.40", ref="INV-42")], [invoice("INV-42", "1000")]) == (
        Status.SUPPORTED,
        Decimal("1000.00"),
        Decimal("0.40"),
    )


def test_the_accepted_total_is_supported_plus_exempt() -> None:
    findings = match(
        [
            cost("c1", "1000", ref="INV-42"),
            cost("c2", "50", category="bank_charges"),
            cost("c3", "70"),
        ],
        [invoice("INV-42", "1000")],
        SETTINGS,
    )
    assert accepted_total(findings) == Decimal(1050)


def test_the_result_does_not_depend_on_input_order() -> None:
    costs = [cost(f"c{i}", "1000", day=date(2026, 3, 1 + i)) for i in range(5)]
    invoices = [invoice(f"A-{i}", "1000", day=date(2026, 3, 1 + i)) for i in range(4)]
    forward = {f.cost.id: (f.status, f.invoices) for f in match(costs, invoices, SETTINGS)}
    backward = {
        f.cost.id: (f.status, f.invoices) for f in match(costs[::-1], invoices[::-1], SETTINGS)
    }
    assert forward == backward


def test_a_split_summing_exactly_beats_one_inside_tolerance() -> None:
    [f] = match(
        [cost("c1", "1000.00")],
        [
            invoice("A-1", "600.00"),
            invoice("A-2", "400.00"),
            invoice("B-1", "700.40"),
            invoice("B-2", "300.00"),
        ],
        SETTINGS,
    )
    assert (f.status, sorted(f.invoices)) == (Status.SUPPORTED, ["A-1", "A-2"])


def test_instalments_that_sum_to_one_invoice_are_each_supported() -> None:
    findings = match(
        [cost("c1", "600"), cost("c2", "400", day=date(2026, 3, 20))],
        [invoice("A-1", "1000")],
        SETTINGS,
    )
    assert [(f.status, f.supported, f.invoices) for f in findings] == [
        (Status.SUPPORTED, Decimal(600), ("A-1",)),
        (Status.SUPPORTED, Decimal(400), ("A-1",)),
    ]
    assert findings[0].basis == "with 1 other cost, one invoice"


def test_instalments_to_an_invoice_for_another_buyer_are_wrong_buyer() -> None:
    findings = match(
        [cost("c1", "600"), cost("c2", "400")], [invoice("A-1", "1000", buyer_pin="")], SETTINGS
    )
    assert {f.status for f in findings} == {Status.WRONG_BUYER}


def test_two_equally_good_sets_of_instalments_go_to_review() -> None:
    findings = match(
        [cost("c1", "600"), cost("c2", "400"), cost("c3", "400")],
        [invoice("A-1", "1000")],
        SETTINGS,
    )
    assert findings[0].status is Status.REVIEW
    assert all(f.supported == 0 for f in findings)


def test_costs_of_another_supplier_do_not_combine() -> None:
    findings = match(
        [cost("c1", "600"), cost("c2", "400", supplier="Ziwa Motors", supplier_pin=OTHER)],
        [invoice("A-1", "1000")],
        SETTINGS,
    )
    assert {f.status for f in findings} == {Status.MISSING}


def vat_invoice(number: str, amount: str, vat: str) -> Invoice:
    return Invoice(
        number=number,
        day=date(2026, 3, 9),
        supplier="MLIMA STATIONERS LIMITED",
        supplier_pin=SUP,
        buyer_pin=BUYER,
        amount=Decimal(amount),
        vat=Decimal(vat),
    )


def test_a_net_ledger_matches_a_gross_download_on_the_net_basis() -> None:
    settings = Settings(buyer_pin=BUYER, basis="net")
    [f] = match(
        [cost("c1", "1000", ref="INV-42")], [vat_invoice("INV-42", "1160", "160")], settings
    )
    assert (f.status, f.supported, f.at_risk) == (Status.SUPPORTED, Decimal(1000), Decimal(0))
    [g] = match([cost("c1", "1000")], [vat_invoice("A-1", "1160", "160")], settings)
    assert (g.status, g.supported) == (Status.SUPPORTED, Decimal(1000))


def test_on_the_gross_basis_the_cost_carries_its_vat() -> None:
    settings = Settings(buyer_pin=BUYER, basis="gross")
    c = Cost("c1", date(2026, 3, 10), "Mlima", SUP, "", Decimal(1000), vat=Decimal(160))
    [f] = match([c], [vat_invoice("A-1", "1160", "160")], settings)
    assert (f.status, f.supported) == (Status.SUPPORTED, Decimal(1000))


def test_a_short_invoice_on_the_gross_basis_supports_in_the_costs_terms() -> None:
    settings = Settings(buyer_pin=BUYER, basis="gross")
    c = Cost("c1", date(2026, 3, 10), "Mlima", SUP, "INV-42", Decimal(1000), vat=Decimal(160))
    [f] = match([c], [vat_invoice("INV-42", "960", "132")], settings)
    assert (f.status, f.supported) == (Status.SUPPORTED, Decimal(800))


def test_by_default_a_net_cost_does_not_match_a_gross_invoice_by_amount() -> None:
    [f] = match([cost("c1", "1000")], [vat_invoice("A-1", "1160", "160")], SETTINGS)
    assert f.status is Status.MISSING


def test_an_unknown_basis_is_refused() -> None:
    import pytest

    with pytest.raises(ValueError, match="basis"):
        Settings(buyer_pin=BUYER, basis="half")


def test_two_costs_sharing_an_id_are_both_judged() -> None:
    findings = match(
        [cost("JV1", "100", ref="A1"), cost("JV1", "200", ref="A2")],
        [invoice("A1", "100"), invoice("A2", "200")],
        SETTINGS,
    )
    assert sorted(f.cost.amount for f in findings) == [Decimal(100), Decimal(200)]
    assert accepted_total(findings) == Decimal(300)


def test_a_name_match_under_another_tax_number_is_review_not_support() -> None:
    [f] = match(
        [cost("c1", "1000", supplier="Mlima Stationers", supplier_pin="TEST-SUP-0009")],
        [invoice("A-1", "1000")],
        SETTINGS,
    )
    assert (f.status, f.supported) == (Status.REVIEW, Decimal(0))
    assert "TEST-SUP-0001" in f.basis


def test_a_credit_note_without_a_supplier_number_nets_its_unique_original() -> None:
    [f] = match(
        [cost("c1", "1000", ref="A1")],
        [invoice("A1", "1000"), invoice("CN1", "400", supplier_pin="", credit_of="A1")],
        SETTINGS,
    )
    assert (f.status, f.supported) == (Status.CREDITED, Decimal(600))


def test_a_refund_reduces_the_claim_and_asks_nobody() -> None:
    findings = match(
        [cost("c1", "1000", ref="A1"), cost("r", "-400")], [invoice("A1", "1000")], SETTINGS
    )
    refund = next(f for f in findings if f.cost.id == "r")
    assert (refund.status, refund.supported, refund.at_risk) == (
        Status.SUPPORTED,
        Decimal(-400),
        Decimal(0),
    )
    assert accepted_total(findings) == Decimal(600)


def test_a_cost_with_one_possible_invoice_is_not_robbed_by_an_earlier_one() -> None:
    a = cost("a", "1000", day=date(2026, 4, 1))
    b = cost("b", "1000", day=date(2026, 4, 5))
    x = invoice("X", "1000", day=date(2026, 4, 3))
    y = invoice("Y", "1000", day=date(2026, 1, 2))
    found = {f.cost.id: f for f in match([a, b], [x, y], SETTINGS)}
    assert (found["a"].invoices, found["b"].invoices) == (("Y",), ("X",))


def test_a_reused_invoice_number_takes_the_one_that_fits() -> None:
    [f] = match(
        [cost("c", "900", day=date(2026, 1, 10), ref="1")],
        [invoice("1", "500", day=date(2025, 1, 9)), invoice("1", "900", day=date(2026, 1, 9))],
        SETTINGS,
    )
    assert f.supported == Decimal(900)


def test_a_part_credited_invoice_without_a_reference_is_credited_not_missing() -> None:
    [f] = match(
        [cost("c", "1000")],
        [invoice("A1", "1000"), invoice("CN1", "400", credit_of="A1")],
        SETTINGS,
    )
    assert (f.status, f.supported) == (Status.CREDITED, Decimal(600))


def test_tolerance_decides_a_match_but_never_supports_past_the_invoice() -> None:
    [f] = match([cost("c", "1000", ref="A1")], [invoice("A1", "999.01")], SETTINGS)
    assert (f.status, f.supported) == (Status.SUPPORTED, Decimal("999.01"))


def test_a_fully_credited_invoice_is_no_part_of_a_split() -> None:
    [f] = match(
        [cost("c", "1000")],
        [
            invoice("A", "600"),
            invoice("B", "400"),
            invoice("Z", "500"),
            invoice("CZ", "500", credit_of="Z"),
        ],
        SETTINGS,
    )
    assert (f.status, sorted(f.invoices)) == (Status.SUPPORTED, ["A", "B"])


def test_numbers_that_differ_only_at_a_separator_are_two_invoices() -> None:
    [f] = match([cost("c", "100", ref="12-3")], [invoice("1-23", "200")], SETTINGS)
    assert f.status is Status.MISSING


def test_a_number_typed_without_its_separator_still_matches_when_amounts_agree() -> None:
    [f] = match(
        [cost("c", "100", ref="123")], [invoice("12-3", "100", day=date(2025, 1, 1))], SETTINGS
    )
    assert (f.status, f.invoices) == (Status.SUPPORTED, ("12-3",))


def test_an_exempt_category_is_exempt_even_when_it_names_an_invoice() -> None:
    [f] = match(
        [cost("c", "50", ref="A1", category="Bank Charges")], [invoice("A1", "50")], SETTINGS
    )
    assert f.status is Status.EXEMPT
