"""A02 independent audit (30 Nov 2026), stream S4: the service order's money in M20.

  M01-N8 / M04-N12  parts, accessories and goods on a repair invoice are parts
          sales (the counter's parts revenue account), not service revenue;
          the cancellation and the credit note mirror the same split.
  M04-N11 a cancelled order's advance (the diagnostic fee) is settled by the
          reason policy: handed back as an M20 refund request, or invoiced as
          the fee of the diagnosis supplied. It was stranded.
  M04-N14 a repair invoice paid at the counter is due on its date (it printed
          "+30 days"), and its print lists the advance and the balance with
          the tender and TrxID.

Driven in the counter / books world of cd_front_desk_finance; journal lines
are printed (account, debit, credit, OU) as the money evidence.
"""

# ruff: noqa: F811  (the posting suite's fixtures are imported and used as parameters)
import json

import pytest
from odoo.addons.cd_billing_engine.tests.test_a02r2_billing import _credit_profile, _supervisor
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_front_desk_finance.tests.test_a02_order_money_reaches_books import (  # noqa: F401
    books,
)
from odoo.addons.cd_front_desk_finance.tests.test_counter_sale_posting import fin  # noqa: F401

pytestmark = [pytest.mark.financial]

POLICY = "cd_billing_engine.cancel_advance_policy"


def _lines(move, label):
    out = []
    for line in move.line_ids.sorted("id"):
        ou = getattr(line, "operating_unit_id", False)
        print(
            "%s JL %s Dr %.2f Cr %.2f OU %s"
            % (label, line.account_id.code, line.debit, line.credit, ou.name if ou else "-")
        )
        out.append((line.account_id, round(line.debit, 2), round(line.credit, 2)))
    return out


def _job(m, lines, state="ready"):
    """The books fixture's job, priced with these estimate lines."""
    env = m.env
    customer = env["res.partner"].create({"name": "S4 parts customer"})
    device = env["fix.device"].create({"device_model_id": m.device.device_model_id.id})
    order = env["fix.service.order"].create(
        {
            "device_id": device.id,
            "customer_id": customer.id,
            "branch_id": m.branch.id,
            "operating_unit_id": m.ou2.id,
            "fault_description": "no power",
            "state": state,
        }
    )
    env["fix.estimate"].create(
        {
            "order_id": order.id,
            "state": "approved",
            "line_ids": [(0, 0, dict(vals)) for vals in lines],
        }
    )
    return order


PART_AND_LABOUR = [
    {"description": "Board", "quantity": 1, "unit_price": 2000.0, "line_type": "part"},
    {"description": "Labour", "quantity": 1, "unit_price": 1000.0, "line_type": "labour"},
]


# ============================================================ M01-N8 / M04-N12


def test_n8_parts_on_a_repair_invoice_credit_parts_revenue_and_the_cancel_mirrors_it(books):
    m = books
    lines = [dict(v) for v in PART_AND_LABOUR]
    lines[0]["product_id"] = m.product.id
    order = _job(m, lines)
    _credit_profile(m, order, limit=100000.0)
    order.with_user(m.fin_manager).action_release_on_credit()
    invoice = m.deliver(order)
    assert invoice.posted_move_id
    issued = _lines(invoice.posted_move_id, "ISSUE")
    credits = {acc: cr for acc, _dr, cr in issued if cr}
    revenue = invoice.total_payable - invoice.vat_amount
    # 2,000 of 3,000 taxable is a part: two thirds of the revenue is parts sales
    assert credits[m.acc.parts] == pytest.approx(round(revenue * 2000.0 / 3000.0, 2))
    assert credits[m.rev] == pytest.approx(round(revenue - credits[m.acc.parts], 2))
    assert credits[m.acc.vat] == pytest.approx(invoice.vat_amount)
    invoice.action_cancel(reason="customer disputes the parts")
    move = m.env["account.move"].search(
        [("ref", "ilike", "CANCEL INV %s" % invoice.name)], order="id desc", limit=1
    )
    mirror = {acc: dr for acc, dr, _cr in _lines(move, "CANCEL") if dr}
    assert mirror[m.acc.parts] == credits[m.acc.parts]
    assert mirror[m.rev] == credits[m.rev]


def test_n8_without_a_parts_account_everything_stays_on_service_revenue(books):
    m = books
    m.params.set_param("cd_front_desk_finance.account_code.parts_revenue", "")
    m.params.set_param("cd_billing_engine.account_code.parts_revenue", "")
    lines = [dict(v) for v in PART_AND_LABOUR]
    lines[0]["product_id"] = m.product.id
    order = _job(m, lines)
    _credit_profile(m, order, limit=100000.0)
    order.with_user(m.fin_manager).action_release_on_credit()
    invoice = m.deliver(order)
    credits = {acc: cr for acc, _dr, cr in _lines(invoice.posted_move_id, "NOPARTS") if cr}
    assert m.acc.parts not in credits
    assert credits[m.rev] == pytest.approx(invoice.total_payable - invoice.vat_amount)


# ===================================================================== M04-N11


def _advance(m, order, amount=500.0, ref=None):
    receipt = (
        m.env["fix.ar.receipt"]
        .sudo()
        .create(
            {
                "company_id": order.company_id.id,
                "operating_unit_id": order.operating_unit_id.id,
                "branch_id": order.branch_id.id,
                "customer_id": order.customer_id.id,
                "amount": amount,
                "method": "cash",
                "reference": ref or "DIAG/S4/%s" % order.id,
                "source_order_id": order.id,
                "is_order_advance": True,
            }
        )
    )
    receipt.action_confirm()
    return receipt


def _diag_product(m):
    code = (
        m.env["ir.config_parameter"]
        .sudo()
        .get_param("cd_billing_engine.diagnostic_fee_product_code")
        or "CHG-DIAG"
    )
    product = m.env["product.product"].search([("default_code", "=", code)], limit=1)
    return product or m.env["product.product"].create(
        {"name": "Diagnostic fee", "default_code": code, "type": "service"}
    )


def test_n11_a_duplicate_or_other_cancel_hands_the_advance_back(books):
    m = books
    sup = _supervisor(m)
    for reason, note in (("duplicate", None), ("other", "customer took the device away")):
        order = m.job(1000.0, state="intake")
        advance = _advance(m, order)
        order.with_user(sup).action_cancel(reason_code=reason, note=note)
        refund = m.env["fix.ar.refund"].sudo().search([("receipt_id", "=", advance.id)])
        assert len(refund) == 1 and refund.state == "requested"
        assert refund.amount == 500.0 and refund.method == "cash"
        assert "advance handed back" in refund.reason
        # nothing is invoiced, and a replay requests nothing twice
        assert not m.env["fix.ar.invoice"].search(
            [("source_model", "=", "fix.service.order"), ("source_id", "=", order.id)]
        )
        order._fix_refund_advances()
        assert m.env["fix.ar.refund"].sudo().search_count([("receipt_id", "=", advance.id)]) == 1


def test_n11_an_abandoned_device_pays_its_diagnosis_from_the_advance(books):
    m = books
    _diag_product(m)
    sup = _supervisor(m)
    order = m.job(1000.0, state="intake")
    advance = _advance(m, order)
    order.with_user(sup).action_cancel(reason_code="abandoned")
    invoice = m.env["fix.ar.invoice"].search(
        [("source_model", "=", "fix.service.order"), ("source_id", "=", order.id)]
    )
    assert invoice.total_payable == pytest.approx(500.0)
    assert "order cancelled: abandoned" in invoice.line_ids[:1].description
    advance.invalidate_recordset(["unapplied_amount"])
    assert advance.unapplied_amount == pytest.approx(0.0)
    assert not m.env["fix.ar.refund"].sudo().search([("receipt_id", "=", advance.id)])
    if invoice.posted_move_id:
        _lines(invoice.posted_move_id, "N11 FEE")


def test_n11_the_policy_is_a_parameter(books):
    m = books
    _diag_product(m)
    sup = _supervisor(m)
    m.env["ir.config_parameter"].sudo().set_param(POLICY, json.dumps({"other": "invoice"}))
    order = m.job(1000.0, state="intake")
    _advance(m, order)
    order.with_user(sup).action_cancel(reason_code="other", note="customer cancelled by phone")
    assert m.env["fix.ar.invoice"].search(
        [("source_model", "=", "fix.service.order"), ("source_id", "=", order.id)]
    )
    assert order._fix_cancel_advance_policy("estimate_declined") == "invoice"
    assert order._fix_cancel_advance_policy("no-such-reason") == "refund"


# ===================================================================== M04-N14


def test_n14_a_counter_paid_invoice_is_due_on_its_date_and_prints_how_it_was_paid(books):
    m = books
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0)
    advance = _advance(m, order, amount=300.0, ref="DIAG-S4-N14")
    due = order._fix_amount_due()
    assert due == pytest.approx(1150.0 - 300.0)
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=due, reference="CTR-S4-N14", source="counter", tender="cash"
    )
    invoice = m.deliver(order)
    invoice.invalidate_recordset()
    assert invoice.state == "paid"
    assert invoice.date_due == invoice.invoice_date
    rows = invoice._fix_print_payment_rows()
    labels = [label for label, _amount in rows]
    assert any(label.startswith("Advance %s (Cash" % advance.name) for label in labels), labels
    assert any(label.startswith("Paid ") and "Cash" in label for label in labels), labels
    assert sum(amount for _l, amount in rows) == pytest.approx(invoice.total_payable)
    # a credit customer's unpaid invoice keeps its terms
    other = m.job(1000.0)
    _credit_profile(m, other, limit=100000.0)
    other.with_user(m.fin_manager).action_release_on_credit()
    unpaid = m.deliver(other)
    assert unpaid.date_due > unpaid.invoice_date
