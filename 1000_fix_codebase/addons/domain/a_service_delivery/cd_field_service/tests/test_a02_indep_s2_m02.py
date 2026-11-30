"""A02 independent audit (30 Nov 2026), stream S2: M02 field cash and dispatch.

  M02-N1 (P0)  a confirmed field cash shortage clears the customer's AR by a
               receipt on the order, Dr staff receivable (the technician) /
               Cr AR; nothing is credited to an expense; the job leaves
               "pending hand-over"; a later hand-in clears the receivable and
               raises no second receipt; the next day does not count it again
  M02-N6       a direct action_dispatch leaves its fix.dispatch.decision
  M02-N7       the D20 overdue alert reaches the technician and dispatchers
  M02-N10      a counted surplus is handed in: Dr drawer / Cr cash overage;
               held past the deadline it blocks dispatch
  M02-N13      an unmapped part is refused unless m15_issue_required is 0;
               a typed unit cost is refused
  M02-N14      on-site corporate credit needs an open credit account

Every journal line asserted carries its account code, debit / credit and
partner; the actors are non-admin users. ``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (the fixtures are imported and used as parameters)
import itertools
from datetime import timedelta

import pytest
from odoo import fields
from odoo.addons.cd_field_service.tests.test_a02_erp_m02 import (  # noqa: F401
    CASHIER_GROUPS,
    _completed_cash,
    _user,
    w,
)
from odoo.addons.cd_field_service.tests.test_a02_p0_m02 import _open_shift, refused

pytestmark = [pytest.mark.financial]

_SEQ = itertools.count(1)
FINANCE = "account.group_account_manager"


@pytest.fixture
def m(w):
    """The M02 world plus the books: AR, drawer cash, the staff receivable,
    the cash overage, and an approved BDT 1,500 job for technician A."""
    env = w.env
    n = next(_SEQ)
    params = env["ir.config_parameter"].sudo()

    def account(key, kind):
        return env["account.account"].create(
            {"code": "S2M%d%s" % (n, key), "name": "S2 %s %d" % (key, n), "account_type": kind}
        )

    w.acc = {
        "ar": account("AR", "asset_receivable"),
        "drawer": account("CIH", "asset_cash"),
        "staff": account("STF", "asset_current"),
        "overage": account("OVR", "income_other"),
    }
    params.set_param("cd_billing_engine.account_code.ar", w.acc["ar"].code)
    params.set_param("cd_billing_engine.account_code.cash", w.acc["drawer"].code)
    params.set_param("cd_cash_position.account_code.branch_cash", w.acc["drawer"].code)
    params.set_param("cd_cash_position.account_code.rider_shortage", w.acc["staff"].code)
    params.set_param("cd_front_desk_finance.account_code.cash_overage", w.acc["overage"].code)
    params.set_param("cd_billing_engine.nid_cash_threshold", "50000")
    params.set_param("cd_cash_position.field_cash_tolerance", "0")
    params.set_param("cd_cash_position.field_cash_escalate_above", "100000")
    if not env["account.journal"].search(
        [("type", "=", "general"), ("company_id", "=", w.co.id)], limit=1
    ):
        env["account.journal"].create({"name": "S2 Misc", "code": "S2M%d" % n, "type": "general"})
    w.finance = _user(w, "s2_m02_fin%d" % n, FINANCE)
    w.cashier = _user(w, "s2_m02_cash%d" % n, *CASHIER_GROUPS)

    def priced(price=1500.0):
        so = w.so()
        env["fix.estimate"].create(
            {
                "order_id": so.id,
                "state": "approved",
                "line_ids": [
                    (0, 0, {"description": "On-site repair", "quantity": 1,
                            "unit_price": price, "line_type": "labour"})
                ],
            }
        )  # fmt: skip
        return so

    w.priced = priced
    return w


def _lines(move):
    return sorted(
        (ln.account_id.code, ln.debit, ln.credit, ln.partner_id.id or False) for ln in move.line_ids
    )


def _balance(env, account, partner=None):
    env.flush_all()
    dom = [("account_id", "=", account.id), ("parent_state", "=", "posted")]
    if partner is not None:
        dom.append(("partner_id", "=", partner.id))
    return round(sum(env["account.move.line"].search(dom).mapped("balance")), 2)


def _count(m, fo, counted, day=None, reason="lost in transit"):
    """Technician A counts; finance confirms (never the technician)."""
    vals = {"employee_id": m.ea.id, "counted_amount": counted}
    if day:
        vals["recon_date"] = day
    if counted is not None:
        vals["variance_reason"] = reason
    recon = m.env["fix.field.cash.recon"].with_user(m.ua).create(vals)
    recon.with_user(m.ua).action_submit()
    recon.with_user(m.finance).action_confirm()
    return recon


def _staff_receipts(m, so):
    return (
        m.env["fix.ar.receipt"]
        .sudo()
        .search([("source_order_id", "=", so.id), ("account_id", "=", m.acc["staff"].id)])
    )


def _tech_partner(m):
    emp = m.ea.sudo()
    return emp.work_contact_id or emp.user_id.partner_id


# =============================================== M02-N1 (P0): full shortage
def test_n1_a_shortage_clears_the_customer_against_the_technician_once(m):
    so = m.priced()
    due = so._fix_amount_due()  # BDT 1,500 + VAT: paid in full on site
    fo = _completed_cash(m, so, due)
    # collected yesterday: the count is yesterday's (the next day is checked below)
    yesterday = fields.Date.context_today(m.env.user) - timedelta(days=1)
    when = fields.Datetime.now() - timedelta(days=1)
    fo.sudo()._guarded().write({"completed_at": when, "onsite_collected_at": when})
    paid_before = m.env["fix.ar.receipt"].sudo().search_count([])

    recon = _count(m, fo, 0.0, day=yesterday)

    assert recon.variance == -due and recon.shortage_booked
    assert (fo.onsite_payment_state, fo.cash_short_amount) == ("short_staff", due)
    receipt = _staff_receipts(m, so)
    assert len(receipt) == 1 and receipt.amount == due and receipt.method == "cash"
    assert not receipt.is_order_advance and receipt.reference == "COD/%s" % fo.name
    tech = _tech_partner(m)
    # Dr staff receivable (the technician) / Cr AR (the customer)
    assert _lines(receipt.posted_move_id) == sorted(
        [
            (m.acc["staff"].code, due, 0.0, tech.id),
            (m.acc["ar"].code, 0.0, due, so.customer_id.id),
        ]
    )
    # the order is paid and verified: the device may go home
    assert so.settlement_verified and so.payment_settlement_state == "settled"
    # nothing on the old expense / payroll accounts of the fixture
    for code in ("P0M02SHT", "P0M02PAY"):
        acc = m.env["account.account"].search([("code", "=", code)], limit=1)
        assert _balance(m.env, acc) == 0.0
    assert _balance(m.env, m.acc["staff"], tech) == due
    assert _balance(m.env, m.acc["ar"], so.customer_id) == -due

    # released from D20: the job no longer holds the technician, however old
    fo.sudo()._guarded().write({"onsite_collected_at": fields.Datetime.now() - timedelta(days=6)})
    assert not m.env["fix.field.order"]._fix_overdue_cash_orders(m.ea)
    nxt = m.fo("draft", None)
    nxt.with_user(m.ud).action_dispatch(technician_id=m.ea.id)
    assert nxt.state == "dispatched"

    # the next day does not count the shortage again
    today = (
        m.env["fix.field.cash.recon"]
        .with_user(m.ua)
        .create({"employee_id": m.ea.id, "counted_amount": 0.0})
    )
    assert today.cash_outstanding == 0.0 and today._fix_cash_due() == 0.0
    assert not today._fix_outstanding_orders()
    assert len(_staff_receipts(m, so)) == 1

    # the cash turns up and is handed in: it clears the receivable, no receipt
    shift = _open_shift(m)
    fo.with_user(m.ua).action_handover_field_cash()
    assert fo.onsite_payment_state == "pending_acceptance" and fo.cash_declared_recovery
    assert fo.cash_declared_amount == due
    fo.with_user(m.cashier).action_accept_field_cash()
    assert shift.field_cash_deposited == due
    assert (fo.onsite_payment_state, fo.cash_short_recovered) == ("settled", due)
    assert m.env["fix.ar.receipt"].sudo().search_count([]) == paid_before + 1
    log = (
        m.env["fix.journal.posting.log"]
        .sudo()
        .search([("source_ref", "like", "field_cash_recovery:%" + fo.name + "%")])
    )
    assert _lines(log.move_id) == sorted(
        [
            (m.acc["drawer"].code, due, 0.0, False),
            (m.acc["staff"].code, 0.0, due, tech.id),
        ]
    )
    assert _balance(m.env, m.acc["staff"], tech) == 0.0
    assert _balance(m.env, m.acc["ar"], so.customer_id) == -due  # paid once
    # once only: there is nothing left to hand in
    assert refused(m.env, lambda: fo.with_user(m.ua).action_handover_field_cash())
    if "variance_state" in recon._fields:
        assert recon.variance_state == "recovered"


# ============================================ M02-N1: part of the cash short
def test_n1_a_partial_shortage_leaves_the_rest_to_hand_in(m):
    so = m.priced()
    fo = _completed_cash(m, so, 1500)
    recon = _count(m, fo, 1000.0)
    assert recon.variance == -500.0
    assert (fo.onsite_payment_state, fo.cash_short_amount) == ("pending_handover", 500.0)
    assert fo._fix_cash_to_hand_in() == 1000.0
    receipt = _staff_receipts(m, so)
    assert receipt.amount == 500.0 and not so.settlement_verified
    assert so.amount_verified_bdt == 500.0
    # the rest comes in as ordinary field cash: a drawer receipt of 1,000
    shift = _open_shift(m)
    fo.with_user(m.ua).action_handover_field_cash()
    assert fo.cash_declared_amount == 1000.0 and not fo.cash_declared_recovery
    fo.with_user(m.cashier).action_accept_field_cash()
    assert shift.field_cash_deposited == 1000.0
    drawer = (
        m.env["fix.ar.receipt"]
        .sudo()
        .search([("source_order_id", "=", so.id), ("account_id", "=", m.acc["drawer"].id)])
    )
    assert sum(drawer.mapped("amount")) == 1000.0
    assert so.settlement_verified
    # the 500 is still the technician's: the job says so and D20 does not block
    assert fo.onsite_payment_state == "short_staff" and fo._fix_cash_short_open() == 500.0
    assert not m.env["fix.field.order"]._fix_overdue_cash_orders(m.ea)
    assert _balance(m.env, m.acc["ar"], so.customer_id) == -1500.0


# ============================================ M02-N1: no expense, model call
def test_n1_the_model_level_expense_booking_is_refused(m):
    err = refused(
        m.env,
        lambda: m.env["fix.cash.shift"]._fix_book_field_cash_shortage(m.ea, 100.0, "FCR/X"),
    )
    assert err and "booked on the orders" in err


# ============================================================ M02-N10 surplus
def test_n10_a_surplus_is_handed_in_to_the_cash_overage(m):
    so = m.priced()
    fo = _completed_cash(m, so, 1500)
    shift = _open_shift(m)
    fo.with_user(m.ua).action_handover_field_cash()
    fo.with_user(m.cashier).action_accept_field_cash()
    recon = _count(m, fo, 200.0, reason="customer tip not returned")
    assert recon.variance == 200.0 and recon.overage_amount == 200.0
    assert not recon.shortage_booked
    # the technician cannot take his own surplus in
    m.ua.sudo().write({"group_ids": [(4, m.env.ref(g).id) for g in CASHIER_GROUPS]})
    assert refused(m.env, lambda: recon.with_user(m.ua).action_accept_overage())
    # held past the deadline, it blocks dispatch
    recon.sudo().write({"confirmed_at": fields.Datetime.now() - timedelta(days=5)})
    nxt = m.fo("draft", None)
    err = refused(m.env, lambda: nxt.with_user(m.ud).action_dispatch(technician_id=m.ea.id))
    assert err and "surplus" in err
    recon.with_user(m.cashier).action_accept_overage()
    assert shift.field_cash_deposited == 1700.0
    assert _lines(recon.overage_move_id) == sorted(
        [(m.acc["drawer"].code, 200.0, 0.0, False), (m.acc["overage"].code, 0.0, 200.0, False)]
    )
    assert refused(m.env, lambda: recon.with_user(m.cashier).action_accept_overage())
    nxt.with_user(m.ud).action_dispatch(technician_id=m.ea.id)
    assert nxt.state == "dispatched"


# ==================================================== M02-N7 / N10 alerts
def test_n7_overdue_field_cash_and_unreconciled_days_are_alerted_once(m):
    fo = _completed_cash(m, m.priced(), 1500)
    when = fields.Datetime.now() - timedelta(days=4)
    fo.sudo()._guarded().write({"completed_at": when, "onsite_collected_at": when})
    Order = m.env["fix.field.order"]
    assert Order._cron_alert_overdue_field_cash() >= 2  # the job and the unreconciled day
    summary = "Field cash overdue: %s" % fo.name
    acts = fo.activity_ids.filtered(lambda a: a.summary == summary)
    assert m.ua in acts.user_id and m.ud in acts.user_id
    day_acts = m.ea.activity_ids.filtered(lambda a: "Field cash not reconciled" in a.summary)
    assert day_acts and m.ud in day_acts.user_id
    before = len(fo.activity_ids) + len(m.ea.activity_ids)
    Order._cron_alert_overdue_field_cash()
    assert len(fo.activity_ids) + len(m.ea.activity_ids) == before


def test_n7_cron_record_exists(m):
    cron = m.env.ref("cd_field_service.ir_cron_field_cash_overdue_alert")
    assert cron.active and "_cron_alert_overdue_field_cash" in cron.code
    assert cron.model_id.model == "fix.field.order"


# ====================================================== M02-N6 dispatch log
def test_n6_a_direct_dispatch_leaves_its_decision_once(m):
    rec = m.fo("pending_dispatch")
    rec.with_user(m.ud).action_dispatch(technician_id=m.ea.id)
    dec = m.env["fix.dispatch.decision"].sudo().search([("field_order_id", "=", rec.id)])
    assert len(dec) == 1 and dec.technician_id == m.ea and dec.decided_by_id == m.ud
    assert dec.decision_type == "dispatch"
    if dec.is_override:
        assert dec.override_reason == "other" and "no override reason" in dec.override_notes
    # through the decision form: one decision, not two
    other = m.fo("pending_dispatch")
    m.env["fix.dispatch.decision"].with_user(m.ud).create(
        {"field_order_id": other.id, "technician_id": m.eb.id,
         "override_reason": "workload_balance"}
    )  # fmt: skip
    assert other.state == "dispatched"
    assert (
        m.env["fix.dispatch.decision"].sudo().search_count([("field_order_id", "=", other.id)]) == 1
    )


# ====================================================== M02-N13 parts
def test_n13_unmapped_parts_fail_closed_and_cost_is_not_typed(m):
    rec = m.fo("in_progress", m.ea)
    product = m.env["product.product"].create(
        {"name": "S2 unmapped", "default_code": "SCREW", "standard_price": 12.0}
    )
    m.env["ir.config_parameter"].sudo().set_param("cd_field_service.m15_issue_required", "")
    Part = m.env["fix.field.order.part"]
    # a typed cost other than the stock cost is refused for a user
    err = refused(
        m.env,
        lambda: Part.with_user(m.ua).create(
            {"field_order_id": rec.id, "product_id": product.id, "unit_cost": 1.0}
        ),
    )
    assert err and "stock cost" in err
    line = Part.with_user(m.ua).create({"field_order_id": rec.id, "product_id": product.id})
    assert line.unit_cost == 12.0
    assert refused(m.env, lambda: line.with_user(m.ua).write({"unit_cost": 1.0}))
    # parameter unset: an unmapped product is refused (fail closed)
    err = refused(m.env, lambda: line.with_user(m.ua).action_consume())
    assert err and "m15_issue_required" in err
    m.env["ir.config_parameter"].sudo().set_param("cd_field_service.m15_issue_required", "0")
    line.with_user(m.ua).action_consume()
    assert line.state == "consumed"


# ====================================================== M02-N14 corporate credit
def test_n14_corporate_credit_needs_an_open_credit_account(m):
    so = m.priced()
    rec = m.fo("in_progress", m.ea, order_id=so.id)
    err = refused(
        m.env, lambda: rec.with_user(m.ua).action_record_collection(payment="corporate_credit 1500")
    )
    assert err and "credit account" in err
    partner = so.customer_id.commercial_partner_id
    profile = (
        m.env["fix.credit.profile"]
        .sudo()
        .create({"customer_id": partner.id, "credit_limit": 1000.0})
    )
    err = refused(
        m.env, lambda: rec.with_user(m.ua).action_record_collection(payment="corporate_credit 1500")
    )
    assert err and "credit limit" in err
    profile.sudo().write({"credit_limit": 5000.0})
    rec.with_user(m.ua).action_record_collection(payment="corporate_credit 1500")
    assert rec.onsite_payment_method == "corporate_credit"
