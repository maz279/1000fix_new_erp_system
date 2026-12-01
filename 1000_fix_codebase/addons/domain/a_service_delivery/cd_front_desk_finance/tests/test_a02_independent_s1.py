"""A02 independent audit (30 Nov 2026), stream S1: counter and branch cash.

M04-N1 (P0) counter cash on a part-paid order reaches an M20 receipt for
               exactly the amount taken, moves the drawer by exactly that,
               and the later field hand-in and the shift count agree
M04-N2         a wallet / card TrxID pays once, counter sales included
M04-N5         a counter cash refund above refund_cash_max is refused
M04-N8         high-value cash is the ORDER's cash, and a part-paid order
               can record its ID check
M04-N10        the order prints its tax invoice and money receipt
M04-N15        a counter posting leg waits out a lock instead of going pending

Non-admin users throughout (the cashiers hold no accounting role); journal
lines are read from the ledger. ``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (fixtures are imported and used as parameters)
import threading

import pytest
from odoo.addons.cd_field_service.tests.test_a02r2_field import (  # noqa: F401
    CASHIER_GROUPS,
    _needs_finance_bridge,
    _on_site,
    _open_shift,
    _so_cls,
    _user,
    give_evidence,
    w,
)
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_front_desk_finance.models import fix_counter_sale_posting as posting
from odoo.addons.cd_front_desk_finance.tests.test_a02_order_money_reaches_books import (  # noqa: F401
    books,
)
from odoo.addons.cd_front_desk_finance.tests.test_counter_sale_posting import (  # noqa: F401
    _balance,
    fin,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox
from odoo.exceptions import UserError
from psycopg2 import errors as pg_errors

pytestmark = [pytest.mark.financial]


def _lines(env, move):
    """(account code, debit, credit, operating unit) of every line."""
    env.flush_all()
    Dim = env["fix.journal.dimension"]
    out = []
    for line in move.line_ids:
        dim = Dim.search([("move_line_id", "=", line.id)], limit=1)
        out.append(
            (line.account_id.code, line.debit, line.credit, dim.operating_unit_id.name or "-")
        )
    return sorted(out)


def _show(env, title, moves):
    for move in moves:
        print("   [%s] %s %s" % (title, move.name, move.journal_id.code))
        for row in _lines(env, move):
            print("      %-14s Dr %10.2f Cr %10.2f OU %s" % row)


# ------------------------------------------------------------------ M04-N1 (P0)
def test_n1_counter_balance_after_a_field_part_is_booked_once_and_counts_clean(books):
    """The audit's L3: a field part payment (unverified), then the counter
    takes the balance in cash, then the technician hands his part in, then
    the drawer is counted."""
    m = books
    env = m.env
    shift = m.shift(as_user=m.so_cashier)
    order = m.job(1000.0)  # due 1,150 (VAT 15%)
    # the technician's part payment on site, recorded by M01 as M02 does
    order.with_context(fd_settlement_tender="cash")._fix_record_settlement(
        500.0, "COD/FO-N1", "field_collection"
    )
    assert (order.payment_settlement_state, order.settlement_verified) == ("partial", False)
    # the counter takes the balance, as the Service Order Cashier
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=650.0, reference="CTR-N1", source="counter", tender="cash"
    )
    order.invalidate_recordset()
    shift.invalidate_recordset()
    # the drawer moved by exactly what was taken (it moved 1,150 before)
    assert shift.sudo().cash_payments == 650.0
    # an M20 receipt for exactly that, though the field part is unverified
    receipts = env["fix.ar.receipt"].search([("source_order_id", "=", order.id)])
    assert receipts.mapped("amount") == [650.0] and receipts.method == "cash"
    assert receipts.state == "confirmed" and receipts.posted_move_id
    assert _lines(env, receipts.posted_move_id) == sorted(
        [(m.acc.drawer.code, 650.0, 0.0, m.ou2.name), (m.ar.code, 0.0, 650.0, m.ou2.name)]
    )
    _show(env, "counter receipt", receipts.posted_move_id)
    assert _balance(env, m.acc.drawer) == 650.0
    assert order.amount_settled_bdt == 1150.0 and order.amount_verified_bdt == 650.0
    assert not order.settlement_verified  # the field part is still the technician's
    # a front-desk cashier cannot verify field cash that is not in a drawer
    with pytest.raises(UserError, match="not in a drawer"):
        order.with_user(m.fd_cashier).action_verify_settlement()
    # the technician hands his 500 in: another cashier counts it into the drawer
    shift.with_user(m.fd_cashier)._post_field_cash(
        500.0, reference="Field cash FO-N1 / %s" % order.name, order=order
    )
    order.invalidate_recordset()
    receipts = env["fix.ar.receipt"].search([("source_order_id", "=", order.id)])
    assert sorted(receipts.mapped("amount")) == [500.0, 650.0]
    assert not receipts.filtered("is_order_advance")  # booked once, never as an advance
    field_receipt = receipts.filtered(lambda r: r.amount == 500.0)
    _show(env, "field hand-in receipt", field_receipt.posted_move_id)
    assert order.settlement_verified and order.amount_verified_bdt == 1150.0
    assert order.settlement_verified_by == m.fd_cashier
    assert _balance(env, m.acc.drawer) == 1150.0
    assert m.ar_of(order.customer_id) == -1150.0
    # the count: float 5,000 + 650 + 500 in the drawer, exactly; no shortage
    shift.invalidate_recordset()
    assert shift.sudo().expected_closing == 6150.0
    m.count(shift.with_user(m.so_cashier), _1000=6, _100=1, _50=1)
    shift.with_user(m.so_cashier).action_confirm_closed()
    shift.invalidate_recordset()
    assert shift.state == "closed" and shift.variance == 0.0
    # drawer GL = the cash the drawer took (the float is not a GL movement here)
    assert _balance(env, m.acc.drawer) == shift.expected_closing - shift.opening_float
    # delivery: the invoice is paid by the two receipts, nothing owed
    invoice = m.deliver(order)
    invoice.invalidate_recordset()
    assert invoice.state == "paid" and invoice.amount_residual == 0.0
    assert m.ar_of(order.customer_id) == 0.0


def test_n1_counter_balance_and_the_m02_hand_in_as_real_users(w, monkeypatch):
    """The same money through M02's own screens: the technician records a
    cash part payment on site and declares it, the counter takes the
    balance, a second cashier accepts the field cash."""
    _needs_finance_bridge(w)
    so = w.so()
    monkeypatch.setattr(_so_cls(w), "_fix_amount_due", lambda self: 1000.0)
    rec = _on_site(w, so)
    rec.with_user(w.ua).action_record_collection(payment="cash 300")
    give_evidence(rec)
    rec.with_user(w.ua).action_complete()
    rec.with_user(w.ua).action_handover_field_cash()
    assert (so.payment_settlement_state, so.settlement_verified) == ("partial", False)
    shift = _open_shift(w)
    counter = _user(w, "s1_n1_counter", *CASHIER_GROUPS)
    so.with_user(counter).action_mark_settled(
        amount_bdt=700.0, reference="CTR-S1-N1", source="counter", tender="cash"
    )
    shift.invalidate_recordset()
    assert shift.cash_payments == 700.0  # 1,000 before the fix
    Receipt = w.env["fix.ar.receipt"]
    assert Receipt.search([("source_order_id", "=", so.id)]).mapped("amount") == [700.0]
    acceptor = _user(w, "s1_n1_acceptor", *CASHIER_GROUPS)
    rec.with_user(acceptor).action_accept_field_cash()
    shift.invalidate_recordset()
    so.invalidate_recordset()
    assert shift.field_cash_deposited == 300.0 and shift.cash_payments == 700.0
    receipts = Receipt.search([("source_order_id", "=", so.id)])
    assert sorted(receipts.mapped("amount")) == [300.0, 700.0]
    assert not receipts.filtered("is_order_advance")
    assert so.settlement_verified and so.amount_verified_bdt == 1000.0
    assert rec.onsite_payment_state == "settled"
    assert shift.expected_closing == shift.opening_float + 1000.0


# ------------------------------------------------------------------ M04-N2
def test_n2_a_wallet_trxid_pays_once_counter_sales_included(books):
    m = books
    env = m.env
    m.shift(as_user=m.so_cashier)
    first = m.confirmed(price=2300.0, method="bkash", trx="S1-TX-DUP")
    assert first.state == "confirmed"
    second = m.sale(None, price=1150.0, method="bkash")
    second.write({"transaction_ref": "s1-tx-dup"})
    with pytest.raises(UserError, match="already paid counter sale"):
        second.with_user(m.cashier).action_confirm()
    assert second.state == "draft"
    # nor does it settle a service order afterwards
    order = m.job(1000.0)
    with pytest.raises(UserError, match="already paid counter sale"):
        order.with_user(m.so_cashier).action_mark_settled(
            amount_bdt=1150.0, reference="S1-TX-DUP", source="counter", tender="bkash"
        )
    assert order.payment_settlement_state == "unpaid"
    # another wallet's transaction with the same text is another transaction
    nagad = m.sale(None, price=1150.0, method="nagad")
    nagad.write({"transaction_ref": "S1-TX-DUP"})
    nagad.with_user(m.cashier).action_confirm()
    assert nagad.state == "confirmed"
    # the sales of one basket share their one payment
    method = env["fix.payment.method"].search(
        [("code", "=", "BKASH"), ("for_counter", "=", True)], limit=1
    )
    if method:
        # the basket is rung up (the workspace writes its lines as the
        # system) and confirmed by the cashier
        basket = env["fix.counter.basket"].create(
            {
                "branch_id": m.branch.id,
                "operating_unit_id": m.ou.id,  # the counter cashier's unit
                "payment_method_id": method.id,
                "transaction_ref": "S1-TX-BASKET",
                "line_ids": [
                    (0, 0, {"product_id": m.service.id, "quantity": 1, "unit_price": 500}),
                    (0, 0, {"product_id": m.service.id, "quantity": 2, "unit_price": 500}),
                ],
            }
        )
        basket.with_user(m.cashier).action_confirm()
        assert basket.state == "confirmed" and len(basket.sale_ids) == 2


# ------------------------------------------------------------------ M04-N5
def test_n5_a_counter_cash_refund_above_the_m20_cap_is_refused(books):
    m = books
    m.params.set_param("cd_billing_engine.refund_cash_max", "")  # unset: BDT 10,000
    shift = m.shift(as_user=m.so_cashier, opening=20000.0)
    big = m.confirmed(price=15000.0, shift=shift)
    with pytest.raises(UserError, match="BRU-ARB-11"):
        big.with_user(m.cashier).action_request_refund(reason="customer_cancelled")
    assert big.refund_state == "none"
    shift.invalidate_recordset()
    assert shift.sudo().cash_refunds == 0.0
    small = m.confirmed(price=9000.0, shift=shift)
    m.refund(small)
    assert small.state == "refunded"
    shift.invalidate_recordset()
    assert shift.sudo().cash_refunds == 9000.0
    # a refund requested before the cap was lowered is refused at the payout
    m.params.set_param("cd_billing_engine.refund_cash_max", "20000")
    later = m.confirmed(price=12000.0, shift=shift)
    later.with_user(m.cashier).action_request_refund(reason="customer_cancelled")
    m.params.set_param("cd_billing_engine.refund_cash_max", "10000")
    with pytest.raises(UserError, match="BRU-ARB-11"):
        approve_via_inbox(later, m.manager)
    later.invalidate_recordset()
    assert later.state == "confirmed"


# ------------------------------------------------------------------ M04-N8
def test_n8_high_value_cash_is_the_orders_cash_and_a_part_paid_order_checks(books, monkeypatch):
    m = books
    env = m.env
    env["fix.tax.parameter"].sudo().create(
        {
            "company_id": env.company.id,
            "key": "nid_cash_threshold",
            "value": 50000.0,
            "date_from": "2020-01-01",
        }
    )
    notice = (
        env["fix.transparency.notice"]
        .sudo()
        .create({"version": "S1.%d" % m.branch.id, "text_en": "NID for cash", "text_bn": "এনআইডি"})
    )
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0)
    monkeypatch.setattr(type(order), "_fix_amount_due", lambda self: 80000.0)
    order.with_context(fd_settlement_tender="cash")._fix_record_settlement(
        40000.0, "COD/FO-N8", "field_collection"
    )
    assert order.payment_settlement_state == "partial"
    # 40,000 on site + 40,000 at the counter: 80,000 in cash, above 50,000
    with pytest.raises(UserError, match="BRU-FRD-04"):
        order.with_user(m.so_cashier).action_mark_settled(
            amount_bdt=40000.0, reference="CTR-N8", source="counter", tender="cash"
        )
    # the part-paid order takes its ID check (it was a dead end)
    check = (
        env["fix.cash.id.check"]
        .with_user(m.so_cashier)
        .create(
            {
                "order_id": order.id,
                "partner_id": order.customer_id.id,
                "notice_version_id": notice.id,
                "notice_presented": True,
                "nid_number": "1990123456",
            }
        )
    )
    assert check.amount == 80000.0 and check.nid_last4 == "3456"
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=40000.0, reference="CTR-N8", source="counter", tender="cash"
    )
    receipt = env["fix.ar.receipt"].search([("source_order_id", "=", order.id)])
    assert receipt.amount == 40000.0 and receipt.cash_id_check_id == check


# ------------------------------------------------------------------ M04-N10
def test_n10_the_order_prints_its_tax_invoice_and_money_receipt(books):
    m = books
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0)
    with pytest.raises(UserError, match="nothing was paid"):
        order.with_user(m.so_cashier).action_print_money_receipt()
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=1150.0, reference="CTR-N10", source="counter", tender="cash"
    )
    url = order.with_user(m.so_cashier).action_print_money_receipt()["print_url"]
    assert (
        url == "/report/pdf/cd_doc_suite.report_money_receipt/%s" % order.settlement_receipt_id.id
    )
    with pytest.raises(UserError, match="no issued tax invoice"):
        order.with_user(m.so_cashier).action_print_invoice()
    invoice = m.deliver(order)
    a4 = order.with_user(m.so_cashier).action_print_invoice()["print_url"]
    thermal = order.with_user(m.so_cashier).action_print_invoice(thermal=True)["print_url"]
    assert a4 == "/report/pdf/cd_doc_suite.report_invoice/%s" % invoice.id
    assert thermal == "/report/pdf/cd_doc_suite.report_invoice_receipt/%s" % invoice.id
    name, docs = order._fd_print_document("invoice_80")
    assert name == "cd_doc_suite.report_invoice_receipt" and docs == invoice


# ------------------------------------------------------------------ M04-N15
def test_n15_a_posting_leg_waits_out_a_lock(fin, monkeypatch):
    """A real row lock held by another transaction refuses the first try
    (FOR UPDATE NOWAIT, as the statutory sequence does under load); the leg
    is retried after a short wait and the sale posts."""
    m = fin
    env = m.env
    m.shift()
    lang = env["res.lang"].sudo().search([], limit=1)
    other = env.registry.cursor()
    other.execute("SELECT id FROM res_lang WHERE id = %s FOR UPDATE", [lang.id])
    # the other transaction lets go 0.35 s after the leg first meets it:
    # the first try and the retry after 0.2 s are refused, the one after
    # another 0.5 s gets through
    timer = threading.Timer(0.35, lambda: (other.rollback(), other.close()))
    calls = {"n": 0}
    real = type(env["fix.counter.sale"])._cdff_leg_vat

    def leg_vat(self):
        calls["n"] += 1
        if calls["n"] == 1:
            timer.start()
        self.env.cr.execute("SELECT id FROM res_lang WHERE id = %s FOR UPDATE NOWAIT", [lang.id])
        return real(self)

    monkeypatch.setattr(type(env["fix.counter.sale"]), "_cdff_leg_vat", leg_vat)
    try:
        sale = m.confirmed(price=1150.0, product=m.service)
    finally:
        if timer.is_alive() or calls["n"]:
            timer.join()
        if not other.closed:
            other.rollback()
            other.close()
    assert calls["n"] == 3, "refused twice by the lock, then through"
    assert sale.posting_state == "posted" and sale.mushak_id and sale.gl_move_id
    assert issubclass(pg_errors.LockNotAvailable, posting.LOCK_ERRORS)
