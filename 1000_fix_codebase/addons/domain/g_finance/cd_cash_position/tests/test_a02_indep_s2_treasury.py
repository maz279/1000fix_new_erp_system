"""A02 independent audit (30 Nov 2026), stream S2: the treasury side.

  M02-N2   FR-TRE-017 on real field orders: the day's receipts are found
           through the field order (the reference its hand-over recorded),
           and counted + accepted is compared with collected. An honest
           technician who handed everything in ties out at zero.
  M02-N1   a booked shortage is recovered by payroll deduction:
           Dr payroll (technician) / Cr staff receivable (technician); the
           job then owes nothing, so no later hand-in clears it twice.
  M03-N4   courier freight with no COD to net it from goes on one draft AP
           bill per courier batch, once.
  M03-N6   a rider-liable damage claim books what the rider owes:
           Dr staff receivable (rider) / Cr damage-claim recovery; with no
           recovery account it is put to finance, then booked once.

Non-admin actors; journal lines asserted by account code, side and partner.
"""

# ruff: noqa: F811  (the fixtures are imported and used as parameters)
import pytest
from odoo import fields
from odoo.addons.cd_field_service.tests.test_a02_indep_s2_m02 import (  # noqa: F401
    _balance,
    _completed_cash,
    _count,
    _lines,
    _open_shift,
    _staff_receipts,
    _tech_partner,
    _user,
    m,
    refused,
    w,
)

from .test_a08_m50_controls import c  # noqa: F401 - fixture

pytestmark = [pytest.mark.financial]

ADMIN = "account.group_account_manager"
ACCOUNTANT = "account.group_account_user"


# ======================================================== M02-N2 real flow
def test_n2_an_honest_technician_ties_out_through_the_field_order(m):
    so = m.priced()
    fo = _completed_cash(m, so, 1500)
    shift = _open_shift(m)
    fo.with_user(m.ua).action_handover_field_cash()
    fo.with_user(m.cashier).action_accept_field_cash()
    assert shift.field_cash_deposited == 1500.0
    # field dispatch never sets the service order's technician: the link is
    # the field order (it used to be fix.service.order.technician_id)
    assert not so.technician_id or so.technician_id != m.ea
    recon = _count(m, fo, 0.0)
    assert recon._fix_field_receipts().mapped("amount") == [1500.0]
    assert (recon.receipts_amount, recon._fix_cash_due()) == (1500.0, 1500.0)
    assert recon.receipts_variance == 0.0 and recon.variance_state == "clear"
    assert not recon.shortage_booked and not recon.shortfall_move_id
    assert _balance(m.env, m.acc["staff"]) == 0.0


def test_n2_a_shortage_keeps_the_day_open_until_it_is_recovered(m):
    so = m.priced()
    fo = _completed_cash(m, so, 1500)
    recon = _count(m, fo, 1000.0)
    tech = _tech_partner(m)
    assert recon.receipts_variance == -500.0 and recon.variance_state == "open"
    assert recon.shortfall_amount == 500.0
    assert recon.shortfall_account_id == m.acc["staff"]
    assert recon.shortfall_move_id == _staff_receipts(m, so).posted_move_id

    # finance recovers it from pay, someone other than the confirmer's makers
    payroll = m.env["account.account"].search([("code", "=", "P0M02PAY")], limit=1)
    clearer = _user(m, "s2_m02_clear", ADMIN)
    recon.with_user(clearer).action_clear_variance(reference="PAYROLL/NOV/7", method="payroll")
    assert recon.variance_state == "recovered" and recon.recovery_method == "payroll"
    assert _lines(recon.recovery_move_id) == sorted(
        [(payroll.code, 500.0, 0.0, tech.id), (m.acc["staff"].code, 0.0, 500.0, tech.id)]
    )
    assert _balance(m.env, m.acc["staff"], tech) == 0.0
    assert fo.cash_short_recovered == 500.0 and fo._fix_cash_short_open() == 0.0
    # the 1,000 still held comes in as ordinary cash and settles the job
    _open_shift(m)
    fo.with_user(m.ua).action_handover_field_cash()
    assert fo.cash_declared_amount == 1000.0 and not fo.cash_declared_recovery
    fo.with_user(m.cashier).action_accept_field_cash()
    assert fo.onsite_payment_state == "settled"
    assert _balance(m.env, m.acc["ar"], so.customer_id) == -1500.0
    assert _balance(m.env, m.acc["staff"], tech) == 0.0


# ======================================================== M03-N4 freight to AP
def _freight_world(c):
    env = c.env
    vendor = env["res.partner"].create({"name": "S2 Courier Supplier %s" % c.n})
    courier = env["fix.courier.partner"].create(
        {"name": "S2 Courier %s" % c.n, "code": "S2C%s" % c.n, "base_rate": 60.0,
         "per_kg_rate": 20.0}
    )  # fmt: skip
    product = env["product.product"].create(
        {"name": "S2 courier freight", "default_code": "S2FRT%s" % c.n, "type": "service"}
    )
    bookings = env["fix.courier.booking"]
    for amount in (120.0, 80.0):
        b = env["fix.courier.booking"].create(
            {
                "partner_id": courier.id,
                "charged_amount": amount,
                "awb_no": "AWB%s%d" % (c.n, amount),
            }
        )
        b.sudo()._guarded().write({"state": "delivered", "delivered_on": fields.Date.today()})
        bookings |= b
    return vendor, courier, product, bookings


def test_m03_n4_unnetted_courier_freight_goes_on_one_ap_bill_once(c):
    vendor, courier, product, bookings = _freight_world(c)
    if "fix.vendor.invoice" not in c.env:
        pytest.skip("AP (cd_ap_ext) is not installed")
    params = c.env["ir.config_parameter"].sudo()
    # fail closed: no supplier, no product -> nothing billed
    params.set_param("cd_cash_position.courier_freight_product", product.default_code)
    assert refused(c.env, lambda: courier.with_user(c.acct).action_bill_freight())
    courier.vendor_id = vendor
    params.set_param("cd_cash_position.courier_freight_product", "")
    assert refused(c.env, lambda: courier.with_user(c.acct).action_bill_freight())
    params.set_param("cd_cash_position.courier_freight_product", product.default_code)
    # a plain user does not bill
    assert refused(c.env, lambda: courier.with_user(c.plain).action_bill_freight())

    res = courier.with_user(c.acct).action_bill_freight()
    bill = c.env["fix.vendor.invoice"].sudo().browse(res["bill_ids"])
    assert len(bill) == 1 and bill.vendor_id == vendor and bill.bill_type == "non_po"
    assert bill.approval_state == "draft"
    assert sorted(bill.line_ids.mapped("unit_price")) == [80.0, 120.0]
    assert set(bookings.mapped("freight_bill_ref")) == {bill.invoice_ref}
    # once: nothing left to bill
    assert courier.with_user(c.acct).action_bill_freight() == {"bill_ids": []}


# ======================================================== M03-N6 rider recovery
def test_m03_n6_a_rider_liable_claim_books_what_the_rider_owes(c):
    env = c.env
    c.rider.work_contact_id = env["res.partner"].create({"name": "S2 rider contact %s" % c.n})
    leg = env["fix.consignment"].sudo().create(
        {"operating_unit_id": c.ou.id, "consignment_type": "delivery",
         "scheduled_date": fields.Datetime.now(), "rider_id": c.rider.id}
    )  # fmt: skip
    env.cr.execute("UPDATE fix_consignment SET state = 'in_transit' WHERE id = %s", (leg.id,))
    leg.invalidate_recordset()
    claim = env["fix.damage.claim"].sudo().create(
        {"consignment_id": leg.id, "description": "Screen cracked in the rider's bag",
         "claimed_amount": 800.0, "liability": "rider"}
    )  # fmt: skip
    claim._guarded().write({"state": "settled", "settled_amount": 800.0})
    params = env["ir.config_parameter"].sudo()
    params.set_param("cd_cash_position.account_code.damage_claim_recovery", "")

    # no recovery account: the claim stands, finance is told, nothing posts
    claim._claim_request_rider_recovery(800.0)
    assert not claim._fix_rider_recovery_move()
    assert claim.activity_ids.filtered(lambda a: a.summary == "Rider recovery not booked")

    recovery = env["account.account"].create(
        {"code": "S2REC%s" % c.n, "name": "S2 claim recovery", "account_type": "expense"}
    )
    params.set_param("cd_cash_position.account_code.damage_claim_recovery", recovery.code)
    assert refused(env, lambda: claim.with_user(c.plain).action_book_rider_recovery())
    claim.with_user(c.acct).action_book_rider_recovery()
    move = claim._fix_rider_recovery_move()
    assert _lines(move) == sorted(
        [
            (c.acc["rider_shortage"].code, 800.0, 0.0, c.rider.work_contact_id.id),
            (recovery.code, 0.0, 800.0, False),
        ]
    )
    # once
    claim.with_user(c.acct).action_book_rider_recovery()
    assert claim._fix_rider_recovery_move() == move
    assert _balance(env, c.acc["rider_shortage"], c.rider.work_contact_id) == 800.0
