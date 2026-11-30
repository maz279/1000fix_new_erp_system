# ruff: noqa: F811 (the m6 fixture is imported, and named as test parameters)
# ERP readiness wave (30 Nov 2026), owner decision 4: every approve button goes
# through the M63 approval engine. In M06 the retention hold and the hand-over
# on credit were decided by pressing Approve on the record; both are now routed
# requests decided from the approver's inbox, never by whoever asked.
from datetime import timedelta

import pytest
from odoo.addons.cd_data_case.tests.test_a02_p1p2_cd_data_case import m6  # noqa: F401
from odoo.addons.cd_data_case.tests.test_a02r2_review_m06 import _billed, _user
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

HOLD = "fix.data.retention.hold"
LAB_MANAGER = "cd_data_case.group_data_lab_manager"
CREDIT_DECIDER = "account.group_account_manager"


def _raise_hold(m6, case, user=None):
    return (
        m6.env[HOLD]
        .with_user(user or m6.manager)
        .create(
            {
                "case_id": case.id,
                "reason_type": "legal_hold",
                "reason": "Court order in the customer's dispute",
                "hold_until": case.retention_until + timedelta(days=30),
            }
        )
    )


def test_a_retention_hold_is_requested_on_creation_and_routed_to_another_lab_manager(m6):
    case = m6.handed_over(m6.new_case())
    hold = _raise_hold(m6, case)
    assert hold.approval_state == "pending" and hold.state == "requested"
    routed = assigned(hold)
    assert m6.manager2 in routed and m6.manager not in routed
    assert not routed.filtered(lambda u: not u.has_group(LAB_MANAGER))
    # nobody approves it on the record, not even an eligible lab manager
    with pytest.raises(UserError, match="approver's inbox"), m6.env.cr.savepoint():
        hold.with_user(m6.manager2).action_approve()
    approve_via_inbox(hold, m6.manager2)
    assert hold.state == "approved" and hold.decided_by_id == m6.manager2
    assert hold.approval_state == "approved"


def test_an_inbox_rejection_refuses_the_hold_with_its_reason(m6):
    case = m6.handed_over(m6.new_case())
    hold = _raise_hold(m6, case)
    with pytest.raises(UserError, match="approver's inbox"), m6.env.cr.savepoint():
        hold.with_user(m6.manager2).action_reject(note="no basis for a hold")
    inbox_task(hold, m6.manager2).with_user(m6.manager2).action_reject(
        comment="the dispute was settled"
    )
    assert hold.state == "rejected" and hold.decision_note == "the dispute was settled"
    assert hold.approval_state == "rejected"


def test_releasing_a_requested_hold_withdraws_its_request(m6):
    case = m6.handed_over(m6.new_case())
    hold = _raise_hold(m6, case)
    request = hold.approval_request_id
    hold.with_user(m6.manager).action_release()
    assert hold.state == "released" and hold.approval_state == "none"
    assert request.state == "voided"
    assert not request.task_ids.filtered(lambda t: t.state == "pending")


def test_a_credit_hand_over_is_routed_to_finance_and_decided_from_the_inbox(m6):
    finance = _user(m6, "erprdy.fin", CREDIT_DECIDER)
    case, invoice = _billed(m6)
    with pytest.raises(UserError, match="reason"), m6.env.cr.savepoint():
        case.with_user(m6.manager2).action_request_approval(justification="ok")
    case.with_user(m6.manager2).action_request_approval(
        justification="corporate client on a net-30 account"
    )
    routed = assigned(case)
    assert finance in routed and m6.manager2 not in routed
    assert not routed.filtered(lambda u: not u.has_group(CREDIT_DECIDER))
    assert case.approval_request_id.amount == pytest.approx(case._credit_billable_total())
    # finance itself cannot press it on the case
    with pytest.raises(UserError, match="approver's inbox"), m6.env.cr.savepoint():
        case.with_user(finance).action_approve_credit(note="corporate client on account")
    approve_via_inbox(case, finance)
    assert case.settlement_exception == "credit_approved"
    assert case.settlement_exception_by_id == finance
    assert case.settlement_exception_note == "corporate client on a net-30 account"
    assert invoice.state == "issued" and invoice.issued_by_id == finance


def test_a_paid_or_settled_case_needs_no_credit_approval(m6):
    case, _invoice = _billed(m6)
    case.with_user(m6.manager2).action_waive_charge(note="lab error, goodwill waiver")
    with pytest.raises(UserError, match="needs no approval"), m6.env.cr.savepoint():
        case.with_user(m6.manager2).action_request_approval(
            justification="corporate client on a net-30 account"
        )
