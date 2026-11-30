# ruff: noqa: F811  (the storefront fixtures are imported and used as parameters)
"""A04 ERP audit, round 3 (30 Nov 2026) - per-line RMAs and the promotion
give-back, in the books.

item 3  the legacy RMA names its lines: it restocks only those units and is
        refunded by ONE M20 credit note against the order's invoice, split
        over its lines - the same money path as the return model; returns
        and RMAs together never refund more than was sold or paid (journal
        lines shown)
item 2  issuing the M20 credit note of a line RMA gives back the promotion
        budget of the units it returned
"""

from datetime import timedelta

import pytest
from odoo import Command, fields
from odoo.addons.cd_storefront.tests.test_a04_c2_c13_storefront import w  # noqa: F401
from odoo.exceptions import UserError, ValidationError

from .test_a04_erp_r2_books import _delivered, _order, _pay
from .test_storefront_books import _lines, sf  # noqa: F401

pytestmark = [pytest.mark.financial]


def _goods(order):
    return order.sudo().line_ids.filtered(lambda ln: ln.line_type == "product")


def _rma(w, order, qty, condition="grade_a", reason="warranty"):
    rma = (
        w.env["fix.storefront.rma"]
        .with_user(w.operator)
        .create(
            {
                "order_id": order.id,
                "customer_id": order.customer_id.id,
                "reason": reason,
                "line_ids": [Command.create({"order_line_id": _goods(order).id, "quantity": qty})],
            }
        )
    )
    rma.with_user(w.operator).action_approve()
    rma.with_user(w.operator2).action_receive_and_inspect(condition=condition)
    rma.invalidate_recordset()
    return rma


def _issued(w, ret):
    w.refund_approved(ret)
    note = ret.sudo().ar_credit_note_id
    note.with_user(w.acct).action_approve()
    note.with_user(w.acct).action_issue()
    ret.invalidate_recordset()
    note.invalidate_recordset()
    return note


def test_r3_an_rma_line_return_restocks_its_units_and_is_credited_by_line(sf):
    w = sf
    order = _delivered(w, qty=3)
    inv = order.sudo().ar_invoice_id
    assert w.onhand() == 7.0
    rma = _rma(w, order, 2)
    s = rma.sudo()
    assert (s.restock_state, s.line_ids.restock_state) == ("restocked", "restocked")
    assert w.onhand() == 9.0  # two units back, not three
    assert _goods(order).stock_state == "issued"  # one unit is still sold
    note = _issued(w, rma)
    assert (note.invoice_id, note.amount, note.state) == (inv, 5000.0, "issued")
    assert s.line_ids.credit_amount == 5000.0
    assert s.state == "refunded" and "CN/%d" % note.id in (s.credit_note_ref or "")
    assert "Lines returned" in " ".join(note.message_ids.mapped("body"))
    assert _lines(note.posted_move_id) == {
        w.acc.revenue.code: (4347.83, 0.0),
        w.acc.vat.code: (652.17, 0.0),
        w.acc.ar.code: (0.0, 5000.0),
    }


def test_r3_returns_and_rmas_never_refund_more_than_was_sold_or_paid(sf):
    w = sf
    order = _delivered(w, qty=3)
    inv = order.sudo().ar_invoice_id
    assert inv.total_payable == 7500.0
    first = _rma(w, order, 1)
    _issued(w, first)
    line = _goods(order)
    ret = (
        w.env["fix.storefront.return"]
        .with_user(w.operator)
        .create(
            {
                "order_id": order.id,
                "customer_id": order.customer_id.id,
                "reason": "defective",
                "line_ids": [Command.create({"order_line_id": line.id, "quantity": 2})],
            }
        )
    )
    # a refund above what the units cost is refused
    with pytest.raises(ValidationError, match="lines returned"), w.env.cr.savepoint():
        ret.with_user(w.operator).write({"refund_amount": 5000.01})
    ret.with_user(w.operator).action_approve()
    ret.with_user(w.operator2).action_receive_and_inspect(condition="grade_a")
    _issued(w, ret)
    # all three units are back and credited: exactly what was invoiced and paid
    notes = w.env["fix.credit.note"].sudo().search([("invoice_id", "=", inv.id)])
    assert sorted(notes.mapped("amount")) == [2500.0, 5000.0]
    assert sum(notes.mapped("amount")) == inv.total_payable
    # nothing is left to return, by line or as a whole
    with pytest.raises(ValidationError, match="sold 3"), w.env.cr.savepoint():
        _rma(w, order, 1)
    with pytest.raises(ValidationError), w.env.cr.savepoint():
        w.env["fix.storefront.rma"].with_user(w.operator).create(
            {
                "order_id": order.id,
                "customer_id": order.customer_id.id,
                "reason": "warranty",
                "refund_amount": 1.0,
            }
        )
    assert w.onhand() == 10.0


def test_r3_issuing_an_rma_credit_note_gives_the_promotion_back(sf):
    w = sf
    w.params.set_param("cd_rate_card.margin_floor_pct", "0")
    today = fields.Date.context_today(w.env["res.partner"])
    promo = (
        w.env["fix.promotion"]
        .sudo()
        .create(
            {
                "name": "R3 books promo",
                "code": "R3BP-%s" % w.product.id,
                "value": 10.0,
                "channel": "portal",
                "budget_amount": 5000.0,
                "valid_from": today - timedelta(days=1),
                "valid_until": today + timedelta(days=5),
                "catalogue_item_ids": [Command.set(w.product.sudo().catalogue_item_id.ids)],
            }
        )
    )
    promo._guarded().write({"state": "active"})
    order = _pay(w, _order(w, qty=3, method="branch_pickup"))
    order.with_user(w.operator).action_dispatch()
    order.with_user(w.operator).action_deliver()
    assert order.sudo().total_amount == 6750.0  # 3 x 2,250.00
    assert (promo.use_count, promo.budget_used) == (1, 652.17)
    rma = _rma(w, order, 1)
    w.refund_approved(rma)
    assert promo.budget_used == 652.17  # approved is not refunded
    note = rma.sudo().ar_credit_note_id
    note.with_user(w.acct).action_approve()
    note.with_user(w.acct).action_issue()
    assert rma.sudo().state == "refunded" and note.amount == 2250.0
    assert (promo.use_count, promo.budget_used) == (1, 434.78)
    assert _lines(note.posted_move_id) == {
        w.acc.revenue.code: (1956.52, 0.0),
        w.acc.vat.code: (293.48, 0.0),
        w.acc.ar.code: (0.0, 2250.0),
    }
    with pytest.raises(UserError), w.env.cr.savepoint():
        rma.with_user(w.operator).write({"promotion_released": False})
