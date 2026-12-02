# ruff: noqa: F811 - pytest fixtures imported from the suites that define them
# ERP readiness round 2 (1 Dec 2026), customer journey re-test.
#
# N4 (P1): a retail (cash) customer could not spend points. M04 offers Redeem
#     Points at Ready, but the order's invoice is raised only at delivery,
#     after the settlement gate took the money, so it was born paid and M20
#     refused it. Points are applied at the counter now, before payment: the
#     redemption is held on the order, the amount due drops by its value, the
#     cashier takes the rest, and the invoice raised at delivery is settled by
#     the points (Dr loyalty liability / Cr AR) and the cash.
# N5 (P2): with a DOFA ladder in force for the ledger (the REQ-text ladder:
#     Tier 0 up to 500 points), a CC agent posted manual debits of 50 and 500
#     points with no approval. Owner decision D4: a manual debit needs an
#     approval at any size; a ladder may raise the tier, never lower it.
#
# Driven as the counter does it (the M04 books world: a Service Order Cashier,
# an open shift, a priced approved job at Ready), figures computed by hand:
#   job: labour BDT 1,000 + 15% VAT = BDT 1,150 due
#   400 points x BDT 0.50 = BDT 200 (the REQ-10.5 cap is 20% of labour = 200)
#   the cashier takes BDT 950; the invoice (1,150) is settled 200 + 950.
import pytest
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_front_desk_finance.tests.test_a02_order_money_reaches_books import (  # noqa: F401
    books,
)
from odoo.addons.cd_front_desk_finance.tests.test_counter_sale_posting import (  # noqa: F401
    _balance,
    fin,
)
from odoo.addons.cd_loyalty.models.fix_loyalty_capture import _local_today
from odoo.addons.cd_loyalty.models.fix_loyalty_gl import account_param
from odoo.exceptions import AccessError, UserError, ValidationError

REFUSED = (UserError, ValidationError, AccessError)

pytestmark = [pytest.mark.financial]


def _move_lines(move):
    return sorted(
        (ln.account_id.code, round(ln.debit, 2), round(ln.credit, 2), ln.partner_id.id or 0)
        for ln in move.line_ids
    )


@pytest.fixture
def counter(books):
    """The M04 books world with a loyalty programme and a member holding 1,000
    points, its liability and expense account roles configured."""
    m = books
    env = m.env
    company = env.company
    Account = env["account.account"]
    m.liability = Account.create(
        {
            "name": "CX2 loyalty liability",
            "code": "CX2LIAB",
            "account_type": "liability_current",
        }
    )
    m.expense = Account.create(
        {"name": "CX2 loyalty cost", "code": "CX2LEXP", "account_type": "expense"}
    )
    m.params.set_param(account_param("liability"), m.liability.code)
    m.params.set_param(account_param("expense"), m.expense.code)
    m.program = env["fix.loyalty.program"].create(
        {
            "name": "CX2 Points",
            "code": "CX2P",
            "points_per_bdt": 0.01,
            "bdt_per_point": 0.5,
            "min_points_to_redeem": 100,
            "company_id": company.id,
        }
    )
    env["fix.loyalty.tier"].create(
        {"program_id": m.program.id, "name": "Silver", "code": "CX2S", "sequence": 1}
    )
    m.customer = env["res.partner"].create({"name": "CX2 cash member"})
    m.member = env["fix.loyalty.account"].create(
        {"partner_id": m.customer.id, "program_id": m.program.id, "company_id": company.id}
    )
    earn = env["fix.loyalty.ledger"].create(
        {
            "account_id": m.member.id,
            "company_id": company.id,
            "transaction_type": "accrual",
            "points": 1000,
            "notes": "earned on paid repairs",
        }
    )
    earn.action_post()
    m.plain = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "CX2 plain",
                "login": "cx2.plain@test.local",
                "group_ids": [(6, 0, [env.ref("base.group_user").id])],
            }
        )
    )
    return m


def _held(m, order):
    return m.env["fix.loyalty.bill.redemption"].search([("service_order_id", "=", order.id)])


# =========================================================================== N4
def test_n4_cash_customer_spends_points_at_the_counter_before_paying(counter):
    m = counter
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0, customer=m.customer)
    assert order.state == "ready" and order._fix_amount_due() == 1150.0
    liability_before = _balance(m.env, m.liability)

    result = order.with_user(m.so_cashier).action_redeem_loyalty_points(points=400)

    assert result["held_until_invoiced"] is True
    assert result["amount"] == 200.0 and result["amount_due"] == 950.0
    held = _held(m, order)
    assert held.state == "reserved" and held.points == 400 and held.amount == 200.0
    assert held.redeemed_by_id == m.so_cashier and not held.invoice_id
    # the points have left the balance; nothing is in the GL until the invoice
    assert m.member.points_balance == 600
    assert held.ledger_id.points == -400 and held.ledger_id.state == "posted"
    assert _balance(m.env, m.liability) == liability_before
    assert order._fix_amount_due() == 950.0

    # the cashier takes the rest: 950 settles, 949 does not
    with pytest.raises(UserError, match="does not settle"), m.env.cr.savepoint():
        order.with_user(m.so_cashier).action_mark_settled(
            amount_bdt=949.0, reference="CTR-CX2-0", source="counter", tender="cash"
        )
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=950.0, reference="CTR-CX2-1", source="counter", tender="cash"
    )
    cash = order.settlement_receipt_id
    assert cash.amount == 950.0 and cash.state == "confirmed"
    assert m.ar_of(m.customer) == -950.0
    order._check_delivery_settlement_gate()  # the gate is satisfied: no raise

    invoice = m.deliver(order)
    assert invoice and invoice.posted_move_id, invoice and invoice.gl_note
    invoice.invalidate_recordset()
    held.invalidate_recordset()
    # the invoice bills the full 1,150; the points and the cash pay it
    assert invoice.total_payable == 1150.0
    assert invoice.state == "paid" and invoice.amount_residual == 0.0
    assert held.state == "posted" and held.invoice_id == invoice
    receipt = held.receipt_id
    assert receipt.loyalty_redemption and receipt.state == "confirmed"
    assert _move_lines(receipt.posted_move_id) == sorted(
        [
            (m.liability.code, 200.0, 0.0, 0),
            (m.ar.code, 0.0, 200.0, m.customer.id),
        ]
    )
    allocations = m.env["fix.ar.allocation"].search([("invoice_id", "=", invoice.id)])
    assert sorted(allocations.mapped("amount")) == [200.0, 950.0]
    assert m.ar_of(m.customer) == 0.0
    assert _balance(m.env, m.liability) == round(liability_before + 200.0, 2)
    # the order stays settled at 950 for the close gate
    assert order._fix_amount_due() == 950.0 and order._fix_settlement_covers(950.0)
    # the points were spent once
    assert m.member.points_balance == 600
    # the settlement receipt is the redemption's: reversal refused
    with pytest.raises(UserError), m.env.cr.savepoint():
        receipt.with_user(m.fin_manager).action_reverse("typo")


def test_n4_counter_redemption_keeps_the_redemption_rules(counter):
    m = counter
    order = m.job(1000.0, customer=m.customer)
    Order = order.with_user(m.so_cashier)
    # a plain employee may not spend the customer's points
    with pytest.raises(AccessError), m.env.cr.savepoint():
        order.with_user(m.plain).action_redeem_loyalty_points(points=400)
    with pytest.raises(UserError, match="Minimum points"), m.env.cr.savepoint():
        Order.action_redeem_loyalty_points(points=10)
    with pytest.raises(UserError, match="Insufficient balance"), m.env.cr.savepoint():
        Order.action_redeem_loyalty_points(points=5000)
    # REQ-10.5: 401 points = BDT 200.50 > 20% of the BDT 1,000 labour
    with pytest.raises(UserError, match="Redemption capped"), m.env.cr.savepoint():
        Order.action_redeem_loyalty_points(points=401)
    assert m.member.points_balance == 1000 and not _held(m, order)
    assert order._fix_amount_due() == 1150.0
    # one held redemption per order (a double click spends nothing twice)
    Order.action_redeem_loyalty_points(points=200)
    with pytest.raises(UserError, match="already applied"), m.env.cr.savepoint():
        Order.action_redeem_loyalty_points(points=200)
    assert m.member.points_balance == 800 and order._fix_amount_due() == 1050.0
    # not before Ready, and not once the payment is taken
    early = m.job(1000.0, customer=m.customer, state="in_repair")
    with pytest.raises(UserError, match="no issued bill"), m.env.cr.savepoint():
        early.with_user(m.so_cashier).action_redeem_loyalty_points(points=200)
    # a redemption record cannot be typed in
    with pytest.raises(UserError), m.env.cr.savepoint():
        m.env["fix.loyalty.bill.redemption"].with_user(m.so_cashier).create(
            {
                "account_id": m.member.id,
                "service_order_id": order.id,
                "company_id": m.env.company.id,
                "state": "reserved",
            }
        )


def test_n4_unconfigured_liability_refuses_and_deducts_nothing(counter):
    m = counter
    m.params.set_param(account_param("liability"), "")
    order = m.job(1000.0, customer=m.customer)
    with pytest.raises(UserError, match="no GL account is configured"), m.env.cr.savepoint():
        order.with_user(m.so_cashier).action_redeem_loyalty_points(points=400)
    assert m.member.points_balance == 1000 and order._fix_amount_due() == 1150.0


def test_n4_a_cancelled_order_gives_the_held_points_back(counter):
    m = counter
    order = m.job(1000.0, customer=m.customer)
    order.with_user(m.so_cashier).action_redeem_loyalty_points(points=200)
    assert m.member.points_balance == 800
    order.action_cancel(reason_code="other", note="customer took the device unrepaired")
    assert order.state == "cancelled"
    held = _held(m, order)
    assert held.state == "released"
    assert m.member.points_balance == 1000
    back = m.env["fix.loyalty.ledger"].search([("reversal_of_id", "=", held.ledger_id.id)])
    assert back.points == 200 and back.state == "posted" and back.system_generated
    assert held.ledger_id.state == "reversed"


def test_n4_a_held_redemption_is_not_counted_twice_by_the_liability_run(counter):
    """Run 1 books 1,000 points = BDT 500. 400 points (BDT 200) are held at
    the counter: the ledger balance is 600 points at once, the GL waits for the
    invoice. Run 2 values 600 points at 300; the ledger carries 500 - 200 held
    = 300, so run 2 posts nothing, and the invoice's Dr liability 200 then
    takes the account to 300 = the liability on the points left."""
    m = counter
    env = m.env
    Run = env["fix.loyalty.liability.run"]
    today = _local_today(env)
    run1 = Run.create({"program_id": m.program.id, "period_end": today})
    run1.action_calculate()
    run1.action_publish()
    run1._fix_post_liability()
    assert run1.gl_posted and run1.gl_amount == 500.0
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0, customer=m.customer)
    order.with_user(m.so_cashier).action_redeem_loyalty_points(points=400)
    from datetime import timedelta

    run2 = Run.create({"program_id": m.program.id, "period_end": today + timedelta(days=1)})
    run2.action_calculate()
    assert run2.net_liability == 300.0
    assert run2._fix_carrying_amount() == 300.0
    run2.action_publish()
    run2._fix_post_liability()
    assert run2.gl_posted and run2.gl_amount == 0.0 and not run2.gl_move_id
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=950.0, reference="CTR-CX2-RUN", source="counter", tender="cash"
    )
    m.deliver(order)
    assert _balance(env, m.liability) == -300.0


# =========================================================================== N5
def test_n5_a_ladder_in_force_never_removes_the_manual_debit_approval(counter):
    m = counter
    env = m.env
    ladder = env.ref("cd_entity_config.dofa_ladder_loyalty_req")
    ladder.write({"in_force": True})  # the round-2 estate: REQ text in force
    assert env["fix.dofa.ladder"].thresholds_for("fix.loyalty.ledger")[0] == (500.0, "tier_0")
    agent = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "CX2 CC agent",
                "login": "cx2.ccagent@test.local",
                # the loyalty desk role that raises a manual debit (the acl wave
                # created the loyalty officer; there is no "loyalty user" group)
                "group_ids": [
                    (
                        6,
                        0,
                        [
                            env.ref("base.group_user").id,
                            env.ref("cd_loyalty.group_loyalty_officer").id,
                        ],
                    )
                ],
            }
        )
    )
    Ledger = env["fix.loyalty.ledger"].with_user(agent).sudo(False)
    for points, tier in ((50, "tier_1"), (500, "tier_1"), (501, "tier_2")):
        debit = Ledger.create(
            {
                "account_id": m.member.id,
                "transaction_type": "adjustment",
                "points": -points,
                "notes": "CX2 manual debit %d" % points,
            }
        )
        assert debit._dofa_current_tier() == tier, (points, debit._dofa_current_tier())
        with pytest.raises(REFUSED), env.cr.savepoint():
            debit.action_post()
    assert m.member.points_balance == 1000
    # a ladder may RAISE the tier: a Tier 3 first band wins over the D4 floor
    env.ref("cd_entity_config.dofa_band_loyalty_req_1").write({"tier": "tier_3"})
    debit = Ledger.create(
        {"account_id": m.member.id, "transaction_type": "adjustment", "points": -50}
    )
    assert debit._dofa_current_tier() == "tier_3"
    # a manual CREDIT keeps the ladder's own bands (no D4 floor)
    env.ref("cd_entity_config.dofa_band_loyalty_req_1").write({"tier": "tier_0"})
    credit = Ledger.create(
        {"account_id": m.member.id, "transaction_type": "adjustment", "points": 50}
    )
    assert credit._dofa_current_tier() == "tier_0"
