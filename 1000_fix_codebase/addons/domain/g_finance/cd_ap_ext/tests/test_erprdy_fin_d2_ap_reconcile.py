# ERP readiness wave (30 Nov 2026), fin stream D2 (P1): an AP payment clears the
# bills it pays.
#
# The audit (s3b) paid two bills through a payment run: the bills said "paid",
# but the payment's Dr trade payables was never reconciled with the bills' Cr
# lines, so the AP proof (residual of the bills' payable lines) still counted
# them as open and the period close was blocked by a variance.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_ap_ext.tests.test_a08_m52_controls import (  # noqa: F401 (fixture)
    approve,
    approved_run,
    bill,
    c,
    treasury_execute,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox

pytestmark = [pytest.mark.financial]


def _payable(move):
    return move.line_ids.filtered(lambda line: line.account_id.account_type == "liability_payable")


def _ap_row(env):
    from odoo.addons.cd_gl_ext.models.fix_gl_recon import subledger_reconciliation_rows

    rows = subledger_reconciliation_rows(env, env.company)
    return next(r for r in rows if r["label"].startswith("AP"))


def _pay(c, b):
    r = approved_run(c, b)
    r.with_user(c.acc2).action_release()
    treasury_execute(c, r.line_ids.execution_id)
    r.with_user(c.acc2).action_sync_bank_status()
    return r


def test_d2_payment_run_reconciles_the_bill(c):
    b = approve(c, bill(c, 10000.0))
    before = _ap_row(c.env)["breakdown"].get("open_bills")
    bill_ap = _payable(b.move_id)
    assert round(sum(bill_ap.mapped("amount_residual")), 2) == -9000.0
    r = _pay(c, b)
    assert b.payment_state == "paid"
    pay_ap = _payable(r.line_ids.move_id)
    assert all(bill_ap.mapped("reconciled")), "the paid bill's payable line is still open"
    assert all(pay_ap.mapped("reconciled"))
    after = _ap_row(c.env)["breakdown"].get("open_bills")
    # the bill's 9,000 left the sub-ledger with the payment
    assert round(after - before, 2) == 9000.0


def test_d2_netted_debit_note_is_cleared_with_the_bill(c):
    b = approve(c, bill(c, 10000.0))
    note = (
        c.env["fix.vendor.note"]
        .with_user(c.acc1)
        .create(
            {
                "invoice_id": b.id,
                "note_type": "decrease",
                "mushak_ref": "67-D2-1",
                "note_date": b.invoice_date,
                "amount": 1000.0,
            }
        )
    )
    approve_via_inbox(note, c.acc2, requester=c.acc1)
    assert note.state == "approved"
    r = _pay(c, b)
    line = r.line_ids
    assert note in line.note_ids
    lines = _payable(b.move_id) | _payable(line.move_id) | _payable(note.move_id)
    assert round(sum(lines.mapped("amount_residual")), 2) == 0.0
    assert all(_payable(b.move_id).mapped("reconciled"))


def test_d2_partial_settlement_leaves_the_residual_open(c):
    """reconcile_payables on a settlement that pays part of a bill: the bill's
    payable line keeps the unpaid part open (partial reconciliation)."""
    from odoo.addons.cd_ap_ext.models.ap_gl import ap_journal, post_ap_move, reconcile_payables

    b = approve(c, bill(c, 10000.0))
    ap_line = _payable(b.move_id)
    journal = ap_journal(c.env, c.env.company, "payment")
    move = post_ap_move(
        c.env,
        c.env.company,
        journal,
        b.invoice_date,
        "D2 partial",
        [
            (ap_line.account_id, "D2 partial", 4000.0, 0.0, b.vendor_id.commercial_partner_id),
            (
                journal.default_account_id,
                "D2 partial",
                0.0,
                4000.0,
                b.vendor_id.commercial_partner_id,
            ),
        ],
    )
    reconcile_payables(c.env, move, b.move_id)
    assert round(ap_line.amount_residual, 2) == -5000.0 and not ap_line.reconciled
    assert _payable(move).reconciled
