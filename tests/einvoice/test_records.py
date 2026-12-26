# SPDX-License-Identifier: MIT
"""How identifiers are compared."""

from __future__ import annotations

import pytest

from consylr.einvoice import records


@pytest.mark.parametrize("written", ["INV-0042", "inv 42", "INV/042", " Inv.42 ", "INV0042"])
def test_one_invoice_number_written_five_ways_is_one_key(written: str) -> None:
    assert records.ref(written) == records.ref("INV-42")


def test_a_suffix_is_part_of_the_number() -> None:
    assert records.ref("INV-42A") != records.ref("INV-42")


def test_zeros_inside_a_number_are_kept() -> None:
    assert records.ref("INV-1002") == records.ref("inv1002") != records.ref("INV-12")


def test_an_empty_reference_is_an_empty_key() -> None:
    assert records.ref(None) == "" == records.ref("")


def test_zeros_dropped_after_a_separator_inside_a_prefix_are_one_key() -> None:
    assert records.ref("NAL35-00432") == records.ref("nal35 432")


@pytest.mark.parametrize(("a", "b"), [("12-3", "1-23"), ("10-01", "101"), ("A-1-2", "A-12")])
def test_a_separator_between_digits_is_part_of_the_number(a: str, b: str) -> None:
    assert records.ref(a) != records.ref(b)


def test_the_loose_key_ignores_every_boundary() -> None:
    assert records.loose_ref("12-3") == records.loose_ref("123")
