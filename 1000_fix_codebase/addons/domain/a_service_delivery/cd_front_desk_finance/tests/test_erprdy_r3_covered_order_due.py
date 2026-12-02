"""ERP readiness round-3 journeys (2 Dec 2026), SVC3-1 (P2, money).

A covered order (AMC contract, warranty cover: a zero-charge basis) showed its
whole estimate as the amount due, and the Service Order Cashier took it in cash
at the counter (receipt RCP/2026/00019, Dr the drawer). The order then closed
as covered_zero_charge with no customer invoice, so the cash sat in the drawer
against nothing. A zero-charge basis covers the whole order (its D21/D22 extra
charges too: no line of it is chargeable), so its amount due is 0 and the
counter refuses to take money for it. A customer-charged order still collects
and bills its extras (test_d21_d22_charges_are_paid_with_the_repair_and_billed).
"""

# ruff: noqa: F811  (the posting suite's fixtures are imported and used as parameters)
from datetime import timedelta

import pytest
from odoo import fields
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_front_desk_finance.tests.test_a02_order_money_reaches_books import (  # noqa: F401
    books,
)
from odoo.addons.cd_front_desk_finance.tests.test_counter_sale_posting import fin  # noqa: F401
from odoo.addons.cd_service_order.models import fix_service_order as so_mod
from odoo.exceptions import UserError

pytestmark = [pytest.mark.financial]

EXTRA = {
    "code": "CHG-TRANSPORT",
    "line_type": "transport",
    "description": "Pick and drop CN-COV",
    "net": 100.0,
}


def _covered(m, category):
    order = m.job(1000.0)
    if category == "warranty":
        m.params.set_param(so_mod.WARRANTY_VERIFIED_PARAM, "0")
        today = fields.Date.context_today(order)
        m.env["fix.warranty"].create(
            {
                "device_id": order.device_id.id,
                "start_date": today - timedelta(days=30),
                "end_date": today + timedelta(days=300),
                "status": "active",
            }
        )
    else:
        m.params.set_param(so_mod.AMC_CONTRACT_PARAM, "0")
    order.sudo()._guarded().write({"order_category": category})
    return order


@pytest.mark.parametrize("category", ["amc", "warranty"])
def test_a_covered_order_owes_nothing_and_the_counter_takes_no_cash(books, monkeypatch, category):
    m = books
    m.shift(as_user=m.so_cashier)
    order = _covered(m, category)
    monkeypatch.setattr(type(order), "_fix_extra_charges", lambda self: [dict(EXTRA)])
    basis = order._fix_zero_charge_basis()
    assert basis.startswith("AMC" if category == "amc" else "warranty cover")
    # the estimate (BDT 1,150) and the extra charge are covered: nothing is due
    assert order._fix_governing_estimate().grand_total == 1150.0
    assert order.with_user(m.so_cashier)._fix_amount_due() == 0.0
    # the cashier cannot take the covered estimate (or any amount) in cash
    for amount in (1265.0, 1150.0, 1.0):
        with pytest.raises(UserError, match="is covered"), m.env.cr.savepoint():
            order.with_user(m.so_cashier).action_mark_settled(
                amount_bdt=amount,
                reference="CTR-COV-%s" % category,
                source="counter",
                tender="cash",
            )
    order.invalidate_recordset()
    assert order.payment_settlement_state == "unpaid" and not order.amount_settled_bdt
    receipts = m.env["fix.ar.receipt"].sudo().search([("source_order_id", "=", order.id)])
    assert not receipts  # nothing reached the drawer or the customer's AR
    # handed over: covered, uninvoiced, and nothing owing on the customer
    assert m.deliver(order) is False
    assert m.ar_of(order.customer_id) == 0.0


def test_the_same_order_without_cover_is_collected_with_its_extras(books, monkeypatch):
    """The control: the customer-charged order still owes the estimate and
    its extra charge, and the counter collects them."""
    m = books
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0)
    monkeypatch.setattr(type(order), "_fix_extra_charges", lambda self: [dict(EXTRA)])
    assert not order._fix_zero_charge_basis()
    due = order.with_user(m.so_cashier)._fix_amount_due()
    assert due == 1265.0
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=due, reference="CTR-NOCOV", source="counter", tender="cash"
    )
    invoice = m.deliver(order)
    invoice.invalidate_recordset()
    assert invoice.state == "paid" and invoice.total_payable == 1265.0
    assert "transport" in invoice.line_ids.mapped("line_type")
