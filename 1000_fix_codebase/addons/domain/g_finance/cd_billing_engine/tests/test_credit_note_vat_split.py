"""A04 round 3 (R3-2 finding): a credit note's revenue and VAT parts must sum
to the note exactly, or its journal entry does not balance."""

from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(
    ("amount", "total", "vat"),
    [
        (2500.0, 5000.0, 652.17),  # half of a 15%-VAT invoice: 2,173.915 / 326.085
        (1.0, 3.0, 0.39),
        (7500.0, 7500.0, 978.26),
        (333.33, 1000.0, 130.43),
    ],
)
def test_the_vat_split_sums_to_the_note(odoo_env, amount, total, vat):
    Note = type(odoo_env["fix.credit.note"])
    fake = SimpleNamespace(
        amount=amount,
        invoice_id=SimpleNamespace(vat_amount=vat, total_payable=total),
        ensure_one=lambda: None,
    )
    revenue, vat_part = Note._vat_split(fake)
    assert round(vat_part, 2) == vat_part and round(revenue, 2) == revenue
    assert round(revenue + vat_part, 2) == amount
    assert abs(vat_part - amount * vat / total) <= 0.005


def test_a_note_on_an_invoice_without_a_total_carries_no_vat(odoo_env):
    Note = type(odoo_env["fix.credit.note"])
    fake = SimpleNamespace(
        amount=100.0,
        invoice_id=SimpleNamespace(vat_amount=0.0, total_payable=0.0),
        ensure_one=lambda: None,
    )
    assert Note._vat_split(fake) == (100.0, 0.0)
