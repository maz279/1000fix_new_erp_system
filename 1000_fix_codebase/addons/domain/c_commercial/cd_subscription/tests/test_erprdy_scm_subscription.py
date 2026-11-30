"""ERP readiness fix wave (30 Nov 2026), stream scm, M39 / IFRS 15.

D3: an Accounting Administrator (account.group_account_manager) reviews a
billing run; the ACL granted the write to Accountants only.
D4: the dry run applies the commit's 31-day backdating rule.
Owner decision 4: the charge-line, lifecycle, transaction-price, price-change,
SSP and contract-modification approvals are M63 requests decided from the
approver's inbox, never by the approve button and never by the requester.
Run as NON-ADMIN users on the live ORM, rolled back.
"""

# ruff: noqa: F811  (the imported fixture `c` is used as a test parameter)
from __future__ import annotations

from datetime import timedelta

import pytest
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import AccessError, UserError, ValidationError

from .test_m39_capture_live import FINANCE_MANAGER, _life, _line, _sub, _user, c  # noqa: F401

REFUSED = (UserError, ValidationError, AccessError)


def _inbox(record, user, comment="ok"):
    task = inbox_task(record.sudo(), user)
    assert task, "%s was not routed %s (routed to %s)" % (
        user.name,
        record.display_name,
        ", ".join(assigned(record.sudo()).mapped("name")),
    )
    return task.with_user(user).action_approve(comment=comment)


# ======================================================================= D3
def test_d3_an_accounting_administrator_reviews_a_billing_run(c):
    admin = _user(c.env, "erp_fm_only", FINANCE_MANAGER)
    _sub(c)
    run = (
        c.env["fix.subscription.billing.run"]
        .with_user(c.billing)
        .create({"as_of": c.today, "customer_id": c.customer.id})
    )
    run.with_user(c.billing).action_dry_run()
    for unit in run.unit_ids.filtered(lambda u: u.state == "exception"):
        unit.with_user(admin).write({"disposition": "skip", "disposition_note": "no contract"})
    run.with_user(admin).action_review()
    assert run.state == "reviewed" and run.reviewed_by_id == admin


# ======================================================================= D4
def test_d4_the_dry_run_applies_the_commits_31_day_backdating_rule(c, monkeypatch):
    Run = type(c.env["fix.subscription.billing.run"])
    # isolate the backdating rule: every other unit check passes
    monkeypatch.setattr(Run, "_unit_exception", staticmethod(lambda sub: (False, False)))
    stale = _sub(c, next_invoice_date=c.today - timedelta(days=45))
    fresh = _sub(c, next_invoice_date=c.today)
    run = (
        c.env["fix.subscription.billing.run"]
        .with_user(c.billing)
        .create({"as_of": c.today, "customer_id": c.customer.id})
    )
    run.with_user(c.billing).action_dry_run()
    by_sub = {u.subscription_id: u for u in run.unit_ids}
    assert by_sub[stale].state == "exception" and by_sub[stale].cause == "backdated"
    assert "Accounting Manager" in by_sub[stale].detail
    assert by_sub[fresh].state == "ready"


# ============================================================ charge line
def test_a_charge_line_is_approved_from_a_billing_users_inbox(c):
    sub = _sub(c)
    line = _line(c, sub)
    with pytest.raises(UserError, match="approver's inbox"), c.env.cr.savepoint():
        line.with_user(c.billing).action_approve()
    line.with_user(c.officer).action_request_approval(justification="new devices")
    routed = assigned(line.sudo())
    assert c.billing in routed and c.officer not in routed
    # what the approver is asked about stays as asked while it waits
    with pytest.raises(UserError, match="awaiting approval"), c.env.cr.savepoint():
        line.with_user(c.officer).write({"unit_rate": 900.0})
    _inbox(line, c.billing)
    assert line.state == "active" and line.approved_by_id == c.billing


# ============================================================ lifecycle
def test_a_cancellation_is_decided_in_a_billing_users_inbox(c):
    sub = _sub(c)
    req = _life(c, sub, notice_received_on=c.today - timedelta(days=31))
    req.with_user(c.officer).action_submit()
    assert req.approval_state == "pending" and c.officer not in assigned(req.sudo())
    with pytest.raises(UserError, match="approver's inbox"), c.env.cr.savepoint():
        req.with_user(c.billing).action_approve()
    _inbox(req, c.billing)
    sub.invalidate_recordset()
    assert req.state == "applied" and sub.state == "cancelled"


def test_a_pause_is_routed_to_finance_managers_only(c):
    sub = _sub(c)
    req = _life(c, sub, action_type="pause", pause_until=c.today + timedelta(days=30))
    req.with_user(c.officer).action_submit()
    routed = assigned(req.sudo())
    assert c.fm in routed and c.billing not in routed
    _inbox(req, c.fm)
    sub.invalidate_recordset()
    assert sub.state == "paused"


# ============================================================ subscription price
def test_a_transaction_price_is_approved_from_the_inbox_not_by_its_requester(c):
    sub = _sub(c)
    sub.with_user(c.billing).action_request_contract_value(
        contract_value=360000.0, reason="signed contract value"
    )
    assert sub.approval_state == "pending" and sub.approval_kind == "contract_value"
    # BDT 360,000 is above the Accountant's direct band: the Accounting
    # Administrator decides it, never the requester
    routed = assigned(sub.sudo())
    assert c.fm in routed and c.billing not in routed and c.billing2 not in routed
    with pytest.raises(UserError, match="approver's inbox"), c.env.cr.savepoint():
        sub.with_user(c.fm).action_approve_contract_value()
    _inbox(sub, c.fm)
    assert sub.contract_value == 360000.0 and not sub.contract_value_requested_by_id


def test_a_transaction_price_within_the_band_goes_to_another_accountant(c):
    sub = _sub(c)
    sub.with_user(c.billing).action_request_contract_value(
        contract_value=5000.0, reason="signed contract value"
    )
    routed = assigned(sub.sudo())
    assert c.billing2 in routed and c.billing not in routed
    _inbox(sub, c.billing2)
    assert sub.contract_value == 5000.0


def test_a_rejected_transaction_price_is_cleared(c):
    sub = _sub(c)
    sub.with_user(c.billing).action_request_contract_value(
        contract_value=360000.0, reason="signed contract value"
    )
    task = inbox_task(sub.sudo(), c.fm)
    task.with_user(c.fm).action_reject(comment="not the signed figure")
    assert not sub.pending_contract_value and not sub.contract_value_requested_by_id
    assert sub.approval_state == "rejected"


# ============================================================ IFRS 15 records
def test_an_ssp_is_approved_by_an_accounting_administrator_from_the_inbox(c):
    ssp = (
        c.env["fix.ssp"]
        .with_user(c.billing)
        .create(
            {
                "obligation_type": c.env["fix.ssp"]._fields["obligation_type"].selection[0][0],
                "value": 1200.0,
                "effective_from": c.today,
                "basis_ref": "ERP readiness test: observable price list",
            }
        )
    )
    ssp.with_user(c.billing).action_submit()
    routed = assigned(ssp.sudo())
    assert c.fm in routed and c.billing not in routed and c.billing2 not in routed
    with pytest.raises(UserError, match="approver's inbox"), c.env.cr.savepoint():
        ssp.with_user(c.fm).action_approve()
    _inbox(ssp, c.fm)
    assert ssp.state == "active" and ssp.approved_by_id == c.fm


# ============================================================ decision 2: read scope
def test_billing_runs_are_read_by_the_billing_roles_not_every_employee(c):
    run = (
        c.env["fix.subscription.billing.run"]
        .with_user(c.billing)
        .create({"as_of": c.today, "customer_id": c.customer.id})
    )
    with pytest.raises(AccessError), c.env.cr.savepoint():
        run.with_user(c.clerk).read(["name"])
    assert run.with_user(c.officer).read(["name"])
    assert run.with_user(c.billing).read(["name"])
