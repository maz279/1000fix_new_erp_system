# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness wave (30 Nov 2026), stream cx, defects D3 and D4.
#
# D3: a published points liability reaches the general ledger (through the
#     loyalty.liability_published consumer and M19's posting API), trued up so
#     a redemption is never counted twice; with the account roles unset the
#     run is not published and the readiness check says why.
# D4: points SETTLE an issued invoice (Dr loyalty liability / Cr AR) from the
#     invoice, by the counter / billing role; nobody can key an off-bill
#     redemption, and a manual debit needs a DOFA approval at every size.
# Run as the people who do the work (billing clerk, finance users, a plain
# employee), on the A08 M20 control-suite company (its own chart). Rolled back.
from datetime import timedelta

import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401
    as_,
    c,
    c_raw,
    inv,
    lines,
)
from odoo.addons.cd_loyalty.models.fix_loyalty_capture import _local_today
from odoo.addons.cd_loyalty.models.fix_loyalty_gl import account_param, readiness_warnings
from odoo.exceptions import AccessError, UserError, ValidationError

OFFICER = "cd_loyalty.group_loyalty_officer"

REFUSED = (UserError, ValidationError, AccessError)


def _relay(env):
    total = 0
    for _ in range(10):
        n = env["fix.event.outbox"].sudo().cron_relay(limit=500)
        total += n
        if not n:
            break
    return total


@pytest.fixture
def loy(c):
    env = c.env
    Account = env["account.account"].with_company(c.company)
    c.liability = Account.create(
        {
            "name": "Loyalty liability",
            "code": "LOYLIAB%s" % c.tag,
            "account_type": "liability_current",
            "company_ids": [(6, 0, c.company.ids)],
        }
    )
    c.expense = Account.create(
        {
            "name": "Loyalty cost",
            "code": "LOYEXP%s" % c.tag,
            "account_type": "expense",
            "company_ids": [(6, 0, c.company.ids)],
        }
    )
    c.program = env["fix.loyalty.program"].create(
        {
            "name": "ERPRDY Points %s" % c.tag,
            "code": "ER%s" % c.tag,
            "points_per_bdt": 0.01,
            "bdt_per_point": 0.5,
            "company_id": c.company.id,
        }
    )
    env["fix.loyalty.tier"].create(
        {"program_id": c.program.id, "name": "Silver", "code": "S%s" % c.tag, "sequence": 1}
    )
    c.account = env["fix.loyalty.account"].create(
        {"partner_id": c.customer.id, "program_id": c.program.id, "company_id": c.company.id}
    )
    earn = env["fix.loyalty.ledger"].create(
        {
            "account_id": c.account.id,
            "company_id": c.company.id,
            "transaction_type": "accrual",
            "points": 1000,
            "notes": "earned on paid repairs",
        }
    )
    earn.action_post()
    return c


def _configure(c):
    params = c.env["ir.config_parameter"].sudo()
    params.set_param(account_param("liability"), c.liability.code)
    params.set_param(account_param("expense"), c.expense.code)


def _today(c):
    """The Dhaka business day the run counts to (the run ends a period at the
    end of a Dhaka day). The UTC date lags it from 18:00 UTC, and a run to the
    UTC date then ends before the points earned "now" were created."""
    return _local_today(c.env)


def _run(c, period_end):
    run = as_(c, c.mgr)["fix.loyalty.liability.run"].create(
        {"program_id": c.program.id, "period_end": period_end, "company_id": c.company.id}
    )
    run.action_calculate()
    return run


# =========================================================================== D3
def test_d3_unconfigured_liability_is_not_published_and_readiness_says_why(loy):
    c = loy
    assert len(readiness_warnings(c.env, c.company)) == 2
    run = _run(c, _today(c))
    with pytest.raises(UserError, match="would not reach the general ledger"):
        run.with_user(c.mgr2).action_publish()
    assert run.state == "calculated"


def test_d3_published_liability_posts_to_the_gl(loy):
    c = loy
    _configure(c)
    assert readiness_warnings(c.env, c.company) == []
    run = _run(c, _today(c))
    assert run.net_liability == 500.0  # 1,000 points x BDT 0.50
    run.with_user(c.mgr2).action_publish()
    _relay(c.env)
    run.invalidate_recordset()
    assert run.gl_posted and run.gl_amount == 500.0
    assert lines(run.gl_move_id) == sorted(
        [(c.expense.code, 500.0, 0.0), (c.liability.code, 0.0, 500.0)]
    )
    assert run.gl_move_id.state == "posted"
    # idempotent: a second delivery posts nothing more
    run.sudo()._fix_post_liability()
    assert c.env["account.move"].search_count([("ref", "like", run.name)]) == 1


def test_d3_and_d4_a_redemption_is_not_counted_twice(loy):
    """Run 1 books 500. 200 points (BDT 100) settle a bill: Dr liability 100.
    Run 2 values the 800 points left at 400; the ledger already carries
    500 - 100 = 400, so run 2 posts nothing. Posting the run's movement
    (-100) instead would have taken the liability to 300."""
    c = loy
    _configure(c)
    run1 = _run(c, _today(c))
    assert run1.net_liability == 500.0
    run1.with_user(c.mgr2).action_publish()
    _relay(c.env)
    invoice = inv(c)
    as_(c, c.billing)["fix.ar.invoice"].browse(invoice.id).action_redeem_loyalty_points(200)
    run2 = _run(c, _today(c) + timedelta(days=1))
    assert run2.net_liability == 400.0 and run2.movement == -100.0
    run2.with_user(c.mgr2).action_publish()
    _relay(c.env)
    run2.invalidate_recordset()
    assert run2.gl_posted and run2.gl_amount == 0.0 and not run2.gl_move_id
    balance = sum(
        c.env["account.move.line"]
        .search([("account_id", "=", c.liability.id), ("parent_state", "=", "posted")])
        .mapped("balance")
    )
    assert round(-balance, 2) == 400.0  # equals the liability on the 800 points left


# =========================================================================== D4
def test_d4_points_settle_an_issued_invoice(loy):
    c = loy
    _configure(c)
    invoice = inv(c)
    assert invoice.state == "issued" and invoice.amount_residual == 11500.0
    result = (
        as_(c, c.billing)["fix.ar.invoice"].browse(invoice.id).action_redeem_loyalty_points(200)
    )
    assert result["amount"] == 100.0 and result["invoice_residual"] == 11400.0
    redemption = c.env["fix.loyalty.bill.redemption"].search([("invoice_id", "=", invoice.id)])
    assert redemption.points == 200 and redemption.redeemed_by_id == c.billing
    receipt = redemption.receipt_id
    assert receipt.state == "confirmed" and receipt.loyalty_redemption
    assert lines(receipt.posted_move_id) == sorted(
        [(c.liability.code, 100.0, 0.0), ("121000", 0.0, 100.0)]
    )
    ar_line = receipt.posted_move_id.line_ids.filtered(lambda ln: ln.credit)
    assert ar_line.partner_id == c.customer
    assert redemption.ledger_id.points == -200 and redemption.ledger_id.state == "posted"
    assert c.account.points_balance == 800
    # the settlement receipt is the redemption's: not confirmable or reversible by hand
    with pytest.raises(UserError):
        receipt.with_user(c.acct).action_reverse("typo")


def test_d4_redemption_refusals_deduct_nothing(loy):
    c = loy
    invoice = inv(c)
    # account roles unset: refused, nothing deducted, nothing settled
    with pytest.raises(UserError, match="no GL account is configured"), c.env.cr.savepoint():
        as_(c, c.billing)["fix.ar.invoice"].browse(invoice.id).action_redeem_loyalty_points(200)
    _configure(c)
    # a plain employee may not spend a customer's points
    with pytest.raises(AccessError), c.env.cr.savepoint():
        as_(c, c.plain)["fix.ar.invoice"].browse(invoice.id).action_redeem_loyalty_points(200)
    draft = inv(c, issue=False)
    with pytest.raises(UserError, match="settle an issued invoice"), c.env.cr.savepoint():
        as_(c, c.billing)["fix.ar.invoice"].browse(draft.id).action_redeem_loyalty_points(200)
    with pytest.raises(UserError, match="Minimum points"), c.env.cr.savepoint():
        as_(c, c.billing)["fix.ar.invoice"].browse(invoice.id).action_redeem_loyalty_points(10)
    with pytest.raises(UserError, match="Insufficient balance"), c.env.cr.savepoint():
        as_(c, c.billing)["fix.ar.invoice"].browse(invoice.id).action_redeem_loyalty_points(5000)
    assert c.account.points_balance == 1000
    assert invoice.amount_residual == 11500.0
    # a redemption record cannot be typed in
    with pytest.raises(UserError), c.env.cr.savepoint():
        c.env["fix.loyalty.bill.redemption"].with_user(c.billing).create(
            {"account_id": c.account.id, "invoice_id": invoice.id, "company_id": c.company.id}
        )


def test_d4_no_off_bill_deduction_without_approval(loy):
    c = loy
    # ERP readiness ACL wave (decision 2): ledger entries are a Loyalty
    # Officer's; a plain employee no longer keys them at all
    officer = (
        c.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "d4 loyalty officer %s" % c.tag,
                "login": "d4-loy-officer-%s@b4m20.test" % c.tag,
                "company_id": c.company.id,
                "company_ids": [(6, 0, c.company.ids)],
                "assigned_operating_unit_ids": [(6, 0, c.ou.ids)],
                "default_operating_unit_id": c.ou.id,
                "group_ids": [(6, 0, [c.env.ref("base.group_user").id, c.env.ref(OFFICER).id])],
            }
        )
    )
    with pytest.raises(AccessError), c.env.cr.savepoint():
        as_(c, c.plain)["fix.loyalty.ledger"].create(
            {"account_id": c.account.id, "transaction_type": "adjustment", "points": -1}
        )
    Ledger = as_(c, officer)["fix.loyalty.ledger"]
    # a keyed 'redemption' with no bill is refused outright
    with (
        pytest.raises(UserError, match="redeemed against the customer's bill"),
        c.env.cr.savepoint(),
    ):
        Ledger.create({"account_id": c.account.id, "transaction_type": "redemption", "points": -10})
    # a manual debit of 10 points needs a Tier 1 approval before it posts
    debit = Ledger.create(
        {
            "account_id": c.account.id,
            "transaction_type": "adjustment",
            "points": -10,
            "notes": "goodwill correction",
        }
    )
    assert debit.dofa_tier_required == "tier_1"
    with pytest.raises(REFUSED), c.env.cr.savepoint():
        debit.action_post()
    assert c.account.points_balance == 1000
